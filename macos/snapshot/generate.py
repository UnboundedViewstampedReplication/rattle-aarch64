#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write snapshot and restore functions in Rattle for the types of a state.

  python3 generate.py demo/types.rt State -o demo/snapshot.rt

Handles structs with named fields, enums with unit or tuple variants, the
integers, bool, String, Vec, Option, Box, tuples, Rc and Rc<RefCell<..>>. An
object reached twice stays one object, and cycles through a RefCell close again.
Anything else is reported with its path and why, and nothing is written.
"""
import argparse
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "trace"))
import sources  # noqa: E402

NUMBERS = {"u8", "u16", "u32", "u64", "usize", "i8", "i16", "i32", "i64", "isize"}
RESOURCES = {"File", "TcpStream", "TcpListener", "UdpSocket", "UnixStream", "Child", "JoinHandle",
             "Thread", "Mutex", "RwLock", "Condvar", "Sender", "Receiver", "Stdin", "Stdout", "Stderr"}
EXTERNAL = {"NonNull", "AtomicPtr", "OwnedFd", "BorrowedFd", "RawFd", "CString", "CStr"}


class Refused(ValueError):
    pass


def split_top(text):
    """Split at commas outside every bracket."""
    parts, depth, last = [], 0, 0
    for i, c in enumerate(text):
        if c in "<([{":
            depth += 1
        elif c in ">)]}" and not (c == ">" and text[i - 1:i] == "-"):
            depth -= 1
        elif c == "," and not depth:
            parts.append(text[last:i])
            last = i + 1
    parts.append(text[last:])
    return [p.strip() for p in parts if p.strip()]


def declarations(text):
    code = sources.masked(text)
    code = re.sub(r"#!?\[[^\]]*\]", lambda m: " " * len(m[0]), code)
    types = {}
    for match in re.finditer(r"\b(struct|enum)\s+(\w+)\s*(<[^{(;]*>)?\s*([{(;])", code):
        kind, name, generics, opener = match.groups()
        if generics or opener != "{":
            types[name] = ("unsupported", "generic, tuple or unit declarations are not handled")
            continue
        depth, end = 1, match.end()
        while depth and end < len(code):
            depth += {"{": 1, "}": -1}.get(code[end], 0)
            end += 1
        entries = split_top(code[match.end():end - 1])
        if kind == "struct":
            fields = []
            for entry in entries:
                field, _, spelled = entry.partition(":")
                fields.append((field.split()[-1], spelled.strip()))
            types[name] = ("struct", fields)
        else:
            variants = []
            for entry in entries:
                shape = re.fullmatch(r"(\w+)\s*(?:\((.*)\))?", entry, re.S)
                if not shape:
                    types[name] = ("unsupported", f"variant {entry.split()[0]} has named fields or a value")
                    break
                variants.append((shape[1], split_top(shape[2] or "")))
            else:
                types[name] = ("enum", variants)
    return types


class Generator:
    def __init__(self, types):
        self.types, self.functions, self.done = types, [], {}
        self.tables, self.problems, self.defaults = [], [], {}

    def parse(self, spelled, path):
        """A type as (kind, arguments...), or None after reporting why not."""
        spelled = " ".join(spelled.split())

        def report(reason):
            self.problems.append(f"{path}: {spelled}: {reason}")

        if spelled.startswith("&"):
            return report("borrowed: the snapshot would not own what it points to")
        if spelled.startswith("*"):
            return report("externally owned: a raw pointer says nothing of who owns it")
        if spelled.startswith("dyn ") or spelled.startswith("impl ") or spelled.startswith("fn(") \
                or spelled.startswith("extern"):
            return report("unsupported: the concrete type is not known")
        if spelled.startswith("(") and spelled.endswith(")"):
            items = [self.parse(p, path) for p in split_top(spelled[1:-1])]
            return None if None in items or not items else ("tuple", *items)
        match = re.fullmatch(r"([\w:]+)\s*(?:<(.*)>)?", spelled)
        if not match:
            return report("unsupported type")
        name, inside = match[1].split("::")[-1], split_top(match[2] or "")
        if name in RESOURCES:
            return report("resource: an open handle cannot be written down")
        if name in EXTERNAL:
            return report("externally owned: it refers to something outside the state")
        if name in NUMBERS or name in ("bool", "String"):
            return (name,) if not inside else report("unexpected arguments")
        if name in ("Vec", "Option", "Box") and len(inside) == 1:
            item = self.parse(inside[0], path)
            return None if item is None else (name, item)
        if name == "Rc" and len(inside) == 1:
            cell = re.fullmatch(r"(?:[\w]+::)*RefCell\s*<(.*)>", inside[0], re.S)
            item = self.parse(cell[1] if cell else inside[0], path)
            return None if item is None else ("cell" if cell else "rc", item)
        if name in self.types and not inside:
            return ("named", name)
        return report("unsupported: not a type declared here or a handled container")

    def spell(self, t):
        kind = t[0]
        if kind == "named":
            return t[1]
        if kind == "tuple":
            return "(" + ", ".join(self.spell(x) for x in t[1:]) + ")"
        if kind == "rc":
            return f"Rc<{self.spell(t[1])}>"
        if kind == "cell":
            return f"Rc<RefCell<{self.spell(t[1])}>>"
        if len(t) > 1:
            return f"{kind}<{self.spell(t[1])}>"
        return kind

    def default(self, t, seen=()):
        """An expression for some value of the type, to stand in while a cycle is read."""
        kind = t[0]
        if kind in NUMBERS:
            return "0"
        if kind == "bool":
            return "false"
        if kind == "String":
            return "String::new()"
        if kind == "Vec":
            return "Vec::new()"
        if kind == "Option":
            return "None"
        if kind in ("Box", "rc", "cell"):
            inner = self.default(t[1], seen)
            if inner is None:
                return None
            return {"Box": "Box::new({})", "rc": "Rc::new({})",
                    "cell": "Rc::new(RefCell::new({}))"}[kind].format(inner)
        if kind == "tuple":
            items = [self.default(x, seen) for x in t[1:]]
            return None if None in items else "(" + ", ".join(items) + ")"
        name = t[1]
        if name in seen:
            return None
        sort, body = self.types[name]
        if sort == "struct":
            items = [(f, self.default(self.parse(s, f"{name}.{f}"), (*seen, name))) for f, s in body]
            if any(v is None for _, v in items):
                return None
            return f"{name} {{ " + ", ".join(f"{f}: {v}" for f, v in items) + " }"
        for variant, arguments in body:
            items = [self.default(self.parse(s, f"{name}::{variant}"), (*seen, name)) for s in arguments]
            if None not in items:
                return f"{name}::{variant}" + (f"({', '.join(items)})" if items else "")
        return None

    def use(self, t):
        """The suffix of the write_ and read_ functions of a type, making them once."""
        if t in self.done:
            return self.done[t]
        suffix = t[1].lower() if t[0] == "named" else f"{t[0].lower()}{len(self.done)}"
        if t[0] == "named":
            suffix = f"{suffix}{len(self.done)}"
        self.done[t] = suffix
        spelled, kind = self.spell(t), t[0]
        if kind in NUMBERS:
            write = "    w.word(&value.to_string());"
            read = f"    r.word().parse::<{kind}>().ok()"
        elif kind == "bool":
            write = '    w.word(if *value { "t" } else { "f" });'
            read = '''    match r.word() {
        "t" => Some(true),
        "f" => Some(false),
        _ => None,
    }'''
        elif kind == "String":
            write = "    w.text(value);"
            read = "    r.text()"
        elif kind == "Vec":
            item = self.use(t[1])
            write = f'''    w.word(&value.len().to_string());
    for item in value {{
        write_{item}(w, item);
    }}'''
            read = f'''    let length = r.word().parse::<usize>().ok()?;
    let mut items = Vec::new();
    for _ in 0..length {{
        items.push(read_{item}(r)?);
    }}
    Some(items)'''
        elif kind == "Option":
            item = self.use(t[1])
            write = f'''    match value {{
        Some(item) => {{
            w.word("s");
            write_{item}(w, item);
        }}
        None => w.word("n"),
    }}'''
            read = f'''    match r.word() {{
        "s" => Some(Some(read_{item}(r)?)),
        "n" => Some(None),
        _ => None,
    }}'''
        elif kind == "Box":
            item = self.use(t[1])
            write = f"    write_{item}(w, &**value);"
            read = f"    Some(Box::new(read_{item}(r)?))"
        elif kind == "tuple":
            items = [self.use(x) for x in t[1:]]
            write = "\n".join(f"    write_{s}(w, &value.{n});" for n, s in enumerate(items))
            read = "".join(f"    let v{n} = read_{s}(r)?;\n" for n, s in enumerate(items))
            read += "    Some((" + ", ".join(f"v{n}" for n in range(len(items))) + "))"
        elif kind in ("rc", "cell"):
            item = self.use(t[1])
            table = f"shared_{suffix}"
            self.tables.append((table, spelled))
            inner = "&*value.borrow()" if kind == "cell" else "&**value"
            write = f'''    let address = Rc::as_ptr(value) as usize;
    let mut i = 0;
    while i < w.{table}.len() {{
        if w.{table}[i] == address {{
            w.word("r");
            w.word(&i.to_string());
            return;
        }}
        i += 1;
    }}
    w.{table}.push(address);
    w.word("o");
    write_{item}(w, {inner});'''
            back = f'''        "r" => {{
            let i = r.word().parse::<usize>().ok()?;
            if i < r.{table}.len() {{ Some(Rc::clone(&r.{table}[i])) }} else {{ None }}
        }}'''
            if kind == "cell":
                empty = self.default(t[1])
                if empty is None:
                    self.problems.append(f"{spelled}: unsupported: no finite value of its contents exists")
                    empty = "return None"
                make = f'''            let made = Rc::new(RefCell::new({empty}));
            r.{table}.push(Rc::clone(&made));
            let contents = read_{item}(r)?;
            *made.borrow_mut() = contents;
            Some(made)'''
            else:
                # Without a cell an object cannot reach itself, but those read
                # inside it were numbered after it, so keep its place.
                make = f'''            let place = r.{table}.len();
            r.{table}.push(Rc::new({self.default(t[1]) or "return None"}));
            let made = Rc::new(read_{item}(r)?);
            r.{table}[place] = Rc::clone(&made);
            Some(made)'''
            read = f'''    match r.word() {{
{back}
        "o" => {{
{make}
        }}
        _ => None,
    }}'''
        else:
            sort, body = self.types[t[1]]
            if sort == "unsupported":
                self.problems.append(f"{t[1]}: unsupported: {body}")
                write, read = "", "    None"
            elif sort == "struct":
                fields = [(f, self.use_parsed(s, f"{t[1]}.{f}")) for f, s in body]
                write = "\n".join(f"    write_{s}(w, &value.{f});" for f, s in fields if s)
                read = "".join(f"    let {f} = read_{s}(r)?;\n" for f, s in fields if s)
                read += f"    Some({t[1]} {{ " + ", ".join(f for f, _ in fields) + " })"
            else:
                arms, cases = [], []
                for tag, (variant, arguments) in enumerate(body):
                    items = [self.use_parsed(s, f"{t[1]}::{variant}") for s in arguments]
                    names = [f"v{n}" for n in range(len(items))]
                    pattern = f"{t[1]}::{variant}" + (f"({', '.join(names)})" if names else "")
                    puts = "".join(f"\n            write_{s}(w, {n});" for n, s in zip(names, items) if s)
                    arms.append(f'        {pattern} => {{\n            w.word("{tag}");{puts}\n        }}')
                    gets = "".join(f"\n            let {n} = read_{s}(r)?;" for n, s in zip(names, items) if s)
                    cases.append(f'        "{tag}" => {{{gets}\n            Some({pattern})\n        }}')
                write = "    match value {\n" + "\n".join(arms) + "\n    }"
                read = "    match r.word() {\n" + "\n".join(cases) + "\n        _ => None,\n    }"
        self.functions.append(f'''fn write_{suffix}(w: &mut Writer, value: &{spelled}) {{
{write}
}}

fn read_{suffix}(r: &mut Reader) -> Option<{spelled}> {{
{read}
}}
''')
        return suffix

    def use_parsed(self, spelled, path):
        t = self.parse(spelled, path)
        return None if t is None else self.use(t)


HELPERS = r'''struct Writer {
    out: String,
TABLES_WRITER}

impl Writer {
    fn word(&mut self, word: &str) {
        if !self.out.is_empty() {
            self.out.push(' ');
        }
        self.out.push_str(word);
    }

    /// Text as the numbers of its characters, so that a word has no spaces.
    fn text(&mut self, text: &str) {
        let mut word = String::from("s");
        for c in text.chars() {
            word.push('.');
            word.push_str(&(c as u32).to_string());
        }
        self.word(&word);
    }
}

struct Reader {
    words: Vec<String>,
    next: usize,
TABLES_READER}

impl Reader {
    fn word(&mut self) -> &str {
        if self.next >= self.words.len() {
            return "";
        }
        let i = self.next;
        self.next += 1;
        &self.words[i]
    }

    fn text(&mut self) -> Option<String> {
        let mut parts = self.word().split('.');
        match parts.next() {
            Some("s") => {}
            _ => return None,
        }
        let mut text = String::new();
        for part in parts {
            text.push(char::from_u32(part.parse::<u32>().ok()?)?);
        }
        Some(text)
    }
}
'''


def generate(source, root):
    """The Rattle module, or Refused with every field that cannot be snapshot."""
    types = declarations(source.read_text(encoding="utf-8"))
    if root not in types:
        raise Refused(f"no struct or enum {root} in {source.name}")
    g = Generator(types)
    top = g.use(("named", root))
    if g.problems:
        raise Refused("\n".join(dict.fromkeys(g.problems)))
    names = sorted({root, *(t[1] for t in g.done if t[0] == "named")})
    imports = ["use std::cell::RefCell;"] if any("RefCell" in s for _, s in g.tables) else []
    imports += ["use std::rc::Rc;"] if g.tables else []
    imports.append(f"use crate::{source.stem}::{{{', '.join(names)}}};")
    helpers = HELPERS.replace("TABLES_WRITER", "".join(f"    {n}: Vec<usize>,\n" for n, _ in g.tables))
    helpers = helpers.replace("TABLES_READER", "".join(f"    {n}: Vec<{s}>,\n" for n, s in g.tables))
    empty = "".join(f", {n}: Vec::new()" for n, _ in g.tables)
    return f'''// Written by macos/snapshot/generate.py from {source.name}. Do not edit.
#![dialect(Rust)]

{chr(10).join(imports)}

{helpers}
{chr(10).join(g.functions)}
pub fn snapshot(value: &{root}) -> String {{
    let mut w = Writer {{ out: String::new(){empty} }};
    write_{top}(&mut w, value);
    w.out
}}

/// None for anything that is not a whole snapshot of this shape.
pub fn restore(text: &str) -> Option<{root}> {{
    let mut words = Vec::new();
    for word in text.split(' ') {{
        words.push(String::from(word));
    }}
    let mut r = Reader {{ words, next: 0{empty} }};
    let value = read_{top}(&mut r)?;
    if r.next == r.words.len() {{ Some(value) }} else {{ None }}
}}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("root")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        text = generate(args.source, args.root)
    except (OSError, ValueError) as error:
        parser.exit(1, f"snapshot: refused\n{error}\n")
    args.output.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
