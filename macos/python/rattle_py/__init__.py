# SPDX-License-Identifier: Apache-2.0
"""Load a single-file Rattle scalar API with a trusted compiler or existing executable."""
from contextlib import contextmanager
import hashlib
import importlib.abc
import importlib.util
import json
import keyword
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tempfile
import types
import weakref

from .runtime import (RANGES, TYPES, CallTimeout, Disagreement, HandleError, PreconditionError,
                      ProtocolError, RattleCrash, RattleError, RattlePanic, Redundant, populate)


class SignatureError(ValueError):
    """The module is outside the supported Rattle interface subset."""


class ProofError(RattleError):
    """The proof checker gave no verdict, so nothing was built."""


class _Lifetime:
    """Keep the compiled file alive until the last exported function is released."""


def _tokens(text):
    """Scan a small declaration subset without interpreting text inside literals."""
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end + 1
        elif text.startswith("/*", i):
            depth, i = 1, i + 2
            while depth and i < len(text):
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            if depth:
                raise SignatureError("unterminated block comment")
        elif text[i] == '"' or text[i] == "'":
            delimiter = text[i]
            i += 1
            while i < len(text) and text[i] != delimiter:
                i += 2 if text[i] == "\\" else 1
            if i >= len(text):
                raise SignatureError("unsupported lifetime or unterminated literal")
            i += 1
            yield "literal"
        else:
            token = TOKEN.match(text, i)
            word = token.group()
            if word in ("r", "br") and token.end() < len(text) and text[token.end()] in '#"':
                raise SignatureError("raw strings and raw identifiers are unsupported")
            yield word
            i = token.end()


TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9][A-Za-z0-9_]*|->|<=|>=|.")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def _identifier(name):
    if not NAME.fullmatch(name) or keyword.iskeyword(name):
        raise SignatureError(f"invalid exported name {name!r}")
    return name


def _exports(source, requires=None):
    """`requires` collects the contracts' preconditions. Without it, a module
    with contracts is refused, as nothing would check them."""
    tokens = list(_tokens(source))
    exports = {}
    i = 0

    def take(expected=None):
        nonlocal i
        if i >= len(tokens) or (expected is not None and tokens[i] != expected):
            raise SignatureError(f"expected {expected or 'a name'} in public function signature")
        i += 1
        return tokens[i - 1]

    records, handles = {}, []

    def scalar():
        value = take()
        if value not in TYPES:
            raise SignatureError(f"unsupported type {value!r}")
        return value

    def named():
        value = take()
        if value not in TYPES and value not in records:
            raise SignatureError(f"unsupported type {value!r}")
        return value

    def result_type():
        if tokens[i:i+1] and tokens[i] in handles:
            return take()
        return named()

    def parameter():
        if tokens[i:i+1] == ["&"]:
            take()
            mutable = tokens[i:i+1] == ["mut"]
            if mutable:
                take()
            if tokens[i:i+1] == ["["]:
                take()
                kind = named()
                take("]")
                if kind == "char":
                    raise SignatureError("a buffer of char has no Python format")
                return ("mutslice:" if mutable else "slice:") + kind
            value = take()
            if value in handles:
                return ("mutref:" if mutable else "ref:") + value
            if not mutable or value not in records:
                raise SignatureError("a reference is a slice, a handle's type or `&mut` of a record")
            return "mut:" + value
        if tokens[i:i+1] and tokens[i] in handles:
            return "own:" + take()
        if tokens[i:i+1] != ["Option"]:
            return named()
        take()
        take("<")
        take("&")
        kind = "opt:" + named()
        take(">")
        return kind

    def c_layout():
        """Whether an attribute just before the `pub` at `i - 1` is `repr(C)`."""
        end = i - 1
        while end and tokens[end - 1] == "]":
            start = end - 1
            while start and tokens[start] != "[":
                start -= 1
            if tokens[start + 1:end - 1] == ["repr", "(", "C", ")"]:
                return True
            end = start - 1
        return False

    def operand(params):
        word = take()
        if re.fullmatch(r"0|[1-9][0-9]*", word):
            return int(word)
        if word not in params or params[word] not in RANGES:
            raise SignatureError(f"a precondition compares integer parameters and literals, not {word!r}")
        return word

    def contracts(function, params):
        """`ensures` is left to the checker. Each `requires` is one comparison,
        which the bridge can test before a call."""
        while tokens[i:i+1] in (["requires"], ["ensures"]):
            if requires is None:
                raise SignatureError("contracts need checked=True, which proves them")
            clause = take()
            if tokens[i:i+1] != ["{"]:
                take()
            take("{")
            if clause == "requires":
                left = operand(params)
                test = take()
                test = {"<=": "≤", ">=": "≥"}.get(test, test)
                if test not in ("<", "≤", ">", "≥", "≡", "≢"):
                    raise SignatureError("a precondition is one comparison")
                requires.setdefault(function, []).append([left, test, operand(params)])
                take("}")
            else:
                depth = 1
                while depth:
                    word = take()
                    depth += (word == "{") - (word == "}")

    def declared(name):
        if name in records or name in handles or name in TYPES:
            raise SignatureError(f"duplicate type {name}")

    def record():
        """`pub struct NAME { pub FIELD: SCALAR, ... }` after `#[repr(C)]`."""
        name = _identifier(take())
        declared(name)
        take("{")
        fields = []
        while tokens[i:i+1] != ["}"]:
            take("pub")
            key = _identifier(take())
            if key in dict(fields):
                raise SignatureError(f"duplicate field {key}")
            take(":")
            fields.append([key, scalar()])
            if tokens[i:i+1] != [","]:
                break
            take(",")
        take("}")
        if not fields:
            raise SignatureError(f"record {name} has no fields")
        records[name] = fields

    nesting = []
    end = {"(": ")", "[": "]", "{": "}"}
    while i < len(tokens):
        word = take()
        if word in end:
            nesting.append(end[word])
        elif word in end.values():
            if not nesting or nesting.pop() != word:
                raise SignatureError("unbalanced delimiters")
        elif not nesting and word == "pub" and tokens[i:i+1] == ["struct"]:
            plain = c_layout()
            take("struct")
            if plain:
                record()
            else:
                # Its fields stay in the program, so Python gets a handle.
                name = _identifier(take())
                declared(name)
                if tokens[i:i+1] != ["{"]:
                    raise SignatureError(f"expected the fields of {name} in braces")
                handles.append(name)
        elif not nesting and word == "pub":
            take("fn")
            name = _identifier(take())
            if name in exports:
                raise SignatureError(f"duplicate public function {name}")
            take("(")
            params = {}
            while tokens[i:i+1] != [")"]:
                key = _identifier(take())
                if key in params:
                    raise SignatureError(f"duplicate argument {key}")
                take(":")
                params[key] = parameter()
                if tokens[i:i+1] != [","]:
                    break
                take(",")
            take(")")
            result = "()"
            if tokens[i:i+1] == ["->"]:
                take()
                result = result_type()
            contracts(name, params)
            take("{")
            nesting.append("}")
            exports[name] = (list(params.items()), result)
    if nesting or not exports:
        raise SignatureError("expected complete top-level pub fn definitions")
    if set(exports) & {*records, *handles}:
        raise SignatureError("a type and a function share a name")
    return exports, records, handles


def _read(source, *, llvm=False, checked=False):
    path = Path(source).resolve(strict=True)
    if path.suffix != ".rt":
        raise SignatureError("expected a single .rt module")
    _identifier(path.stem)
    raw = path.read_bytes()
    if llvm and (len(raw) > 32768 or not raw.isascii()):
        raise SignatureError("LLVM mode accepts at most 32 KiB of ASCII source")
    requires = {} if checked else None
    functions, records, handles = _exports(raw.decode("utf-8"), requires)
    if checked and (handles or any("slice:" in kind for params, _ in functions.values() for _, kind in params)):
        raise SignatureError("checked mode takes scalars, records and optional references")
    if llvm:
        if records or handles:
            raise SignatureError("LLVM mode supports only public u32 functions")
        digest = hashlib.sha256(b"rattle-py:llvm-u32-v1\0" + raw).hexdigest()
        return path, raw, {"functions": functions, "id": digest, "backend": "llvm-u32"}
    digest = hashlib.sha256((b"rattle-py:checked-v1\0" if checked else b"rattle-py:scalar-v1\0") + raw).hexdigest()
    api = {"functions": functions, "id": digest}
    if checked:
        api["checked"], api["requires"] = True, requires
    if records:
        api["records"] = records
    if handles:
        api["handles"] = handles
    return path, raw, api


RUST = {"<": "<", "≤": "<=", ">": ">", "≥": ">=", "≡": "==", "≢": "!="}


def _entrypoint(api):
    """The wrapper's `main`: words from the command line, one result line.

    A module with handles keeps its objects, so its `main` stays and serves one
    request a line from standard input until that closes."""
    records, handles = api.get("records", {}), api.get("handles", [])
    lines = ["#![dialect(Rust)]", "mod bindings;"]
    if handles:
        lines.extend(["fn word(words: &Vec<String>, at: usize) -> String {",
                      "    words[at].clone()", "}",
                      "fn line() -> String {",
                      "    let mut text = String::new();",
                      "    std::io::stdin().read_line(&mut text).unwrap();",
                      "    text", "}"])
    else:
        lines.extend(["fn word(at: usize) -> String {",
                      "    std::env::args().nth(at).unwrap()", "}"])
    lines.extend(["fn main() -> u8 {", "    let command = word(1);"] if not handles else
                 ["fn main() -> u8 {",
                  *(f"    let mut live_{name}: Vec<Option<bindings::{name}>> = Vec::new();" for name in handles),
                  "    loop {",
                  "    let request = line();",
                  "    if request.len() == 0 {",
                  "        break;",
                  "    }",
                  "    let mut words: Vec<String> = Vec::new();",
                  "    for item in request.split_whitespace() {",
                  "        words.push(item.to_string());",
                  "    }",
                  "    let command = word(1);"])
    lines.extend(["    match command.as_str() {",
                  '        "--rattle-api" => {', f'            println!("{api["id"]}");'])
    for name, fields in records.items():
        path = f"bindings::{name}"
        values = [f"std::mem::size_of::<{path}>()", f"std::mem::align_of::<{path}>()",
                  *(f"std::mem::offset_of!({path}, {key})" for key, _ in fields)]
        lines.append(f'            println!("{name}{" {}" * len(values)}", {", ".join(values)});')
    lines.append("        },")
    for name in handles:
        # Dropping the object is the release. An empty slot stops the program.
        lines.extend([f'        "--drop-{name}" => {{',
                      "            let slot = word(2).parse::<usize>().unwrap();",
                      f"            let held = live_{name}[slot].take().unwrap();",
                      "            std::mem::drop(held);",
                      '            println!("()");',
                      "        },"])

    def read(kind, at):
        """An expression for the value whose first word is at `at`."""
        if kind in records:
            fields = ", ".join(f"{key}: {read(one, f'{at} + {n}')}" for n, (key, one) in enumerate(records[kind]))
            return f"bindings::{kind} {{ {fields} }}"
        if kind == "bool":
            return f'word({at}).as_str() == "true"'
        if kind == "char":
            return f"char::from_u32(word({at}).parse::<u32>().unwrap()).unwrap()"
        if kind == "f32":
            return f"f32::from_bits(word({at}).parse::<u32>().unwrap())"
        if kind == "f64":
            return f"f64::from_bits(word({at}).parse::<u64>().unwrap())"
        return f"word({at}).parse::<{kind}>().unwrap()"

    def shown(kind, value):
        if kind in ("f32", "f64"):
            return f"{value}.to_bits()"
        return f"{value} as u32" if kind == "char" else value

    def typed(kind):
        return f"bindings::{kind}" if kind in records else kind

    def parsed(kind, word):
        """An expression for one element from the string `word`."""
        if kind == "char":
            return f"char::from_u32({word}.parse::<u32>().unwrap()).unwrap()"
        if kind == "bool":
            return f'{word} == "true"'
        if kind in ("f32", "f64"):
            return f"{kind}::from_bits({word}.parse::<u{kind[1:]}>().unwrap())"
        return f"{word}.parse::<{kind}>().unwrap()"

    def width(kind):
        return len(records[kind]) if kind in records else 1

    for name, (params, result) in api["functions"].items():
        lines.append('        "' + name + '" => {')
        lines.append("            let mut at: usize = 2;")
        args, back, held = [], [], []
        if any("slice:" in kind for _, kind in params) and not handles:
            lines.extend(["            let mut given = String::new();",
                          "            std::io::Read::read_to_string(&mut std::io::stdin(), &mut given).unwrap();",
                          "            let mut rows = given.lines();"])
        row = "line()" if handles else "rows.next().unwrap()"
        for i, (_, kind) in enumerate(params):
            form, _, element = kind.partition(":")
            if form in ("slice", "mutslice"):
                lines.extend([f"            let mut arg{i}: Vec<{typed(element)}> = Vec::new();",
                              f"            let row{i} = {row};"])
                if element in records:
                    lines.extend([f"            let mut fields{i} = row{i}.split_whitespace();",
                                  f"            while let Some(first) = fields{i}.next() {{",
                                  f"                arg{i}.push(bindings::{element} {{"])
                    for n, (key, one) in enumerate(records[element]):
                        text = "first" if not n else f"fields{i}.next().unwrap()"
                        lines.append(f"                    {key}: {parsed(one, text)},")
                    lines.extend(["                });", "            }"])
                else:
                    lines.extend([f"            for item in row{i}.split_whitespace() {{",
                                  f"                arg{i}.push({parsed(element, 'item')});",
                                  "            }"])
                args.append(f"&mut arg{i}[..]" if form == "mutslice" else f"&arg{i}[..]")
                if form == "mutslice":
                    back.append((i, element, True))
            elif form in ("ref", "mutref", "own"):
                # Out of its table for the call, so that each is borrowed alone.
                lines.extend([f"            let slot{i} = word(at).parse::<usize>().unwrap();",
                              "            at += 1;",
                              f"            let mut arg{i} = live_{element}[slot{i}].take().unwrap();"])
                args.append({"ref": f"&arg{i}", "mutref": f"&mut arg{i}", "own": f"arg{i}"}[form])
                if form != "own":
                    held.append((i, element))
            elif form == "mut":
                lines.extend([f"            let mut arg{i}: {typed(element)} = {read(element, 'at')};",
                              f"            at += {width(element)};"])
                args.append(f"&mut arg{i}")
                back.append((i, element, False))
            elif kind.startswith("opt:"):
                inner = kind[4:]
                lines.extend([
                    f"            let held{i}: Option<{typed(inner)}> = if word(at).as_str() == \"1\" {{",
                    f"                let value = {read(inner, 'at + 1')};",
                    f"                at += {1 + width(inner)};",
                    "                Some(value)",
                    "            } else {",
                    "                at += 1;",
                    "                None",
                    "            };"])
                args.append(f"held{i}.as_ref()")
            else:
                lines.extend([f"            let arg{i}: {typed(kind)} = {read(kind, 'at')};",
                              f"            at += {width(kind)};"])
                args.append(f"arg{i}")
        start = len(lines)
        kept = "bindings::" + result if result in handles else typed(result)
        lines.append(f"            {'' if result == '()' else f'let value: {kept} = '}bindings::{name}({', '.join(args)});")
        for i, element in held:
            lines.append(f"            live_{element}[slot{i}] = Some(arg{i});")

        def show(kind, value, newline=True):
            parts = [shown(one, f"{value}.{key}") for key, one in records[kind]] if kind in records else [shown(kind, value)]
            command = "println" if newline else "    print"
            lines.append(f'            {command}!("{" ".join(["{}"] * len(parts))}", {", ".join(parts)});')

        if result == "()":
            lines.append('            println!("()");')
        elif result in handles:
            lines.extend([f"            live_{result}.push(Some(value));",
                          f'            println!("{{}}", live_{result}.len() - 1);'])
        else:
            show(result, "value")
        for i, element, is_slice in back:
            if is_slice:
                lines.extend([f"            for (index, item) in arg{i}.iter().enumerate() {{",
                              "                if index > 0 {",
                              '                    print!(" ");',
                              "                }"])
                show(element, "(*item)", newline=False)
                lines.extend(["            }", '            println!("");'])
            else:
                show(element, f"arg{i}")
        clauses = api.get("requires", {}).get(name)
        if clauses:
            # The checker has to get each precondition from this test.
            place = {key: f"arg{i}" for i, (key, _) in enumerate(params)}
            tests = " && ".join(f"{place.get(left, left)} {RUST[test]} {place.get(right, right)}"
                                for left, test, right in clauses)
            lines[start:] = [f"            if {tests} {{", *("    " + line for line in lines[start:]),
                             "            } else {", "                return 65;", "            }"]
        lines.append("        },")
    lines.extend(["        _ => return 64,", "    }"])
    if handles:
        lines.extend(["    std::io::Write::flush(&mut std::io::stdout()).unwrap();", "    }"])
    lines.extend(["    0", "}", ""])
    text = "\n".join(lines)
    if handles:
        # In the serving loop a word comes from the request.
        head, loop = text.split("fn main() -> u8 {")
        text = head + "fn main() -> u8 {" + loop.replace("word(", "word(&words, ")
    return text


def _write(raw, api, folder):
    folder.mkdir()
    (folder / "bindings.rt").write_bytes(raw)
    (folder / "main.rt").write_text(_entrypoint(api), encoding="utf-8")
    return folder / "main.rt"


def wrapper(source, directory):
    """Write compiler inputs for a separate, trusted cross.py build."""
    _, raw, api = _read(source)
    return _write(raw, api, Path(directory))


def _checked(raw, api, work, prefix):
    """Prove the module with its wrapper, and build what the verdict covers."""
    prefix = prefix or os.getenv("RATTLE_PY_NATIVE")
    if not prefix:
        raise ValueError("supply prefix or set RATTLE_PY_NATIVE to a Mac kit")
    macos = Path(os.getenv("RATTLE_PY_CHECKOUT") or Path(__file__).resolve().parents[2]).resolve()
    if macos.name != "macos":
        macos = macos / "macos"
    host = macos / "package/dev/host"
    if not (host / "proof.py").is_file():
        raise ValueError("checked builds need this checkout; set RATTLE_PY_CHECKOUT")
    root = _write(raw, api, work / "sources")
    (work / "proof").mkdir()
    # The checker's Python is run apart, with the checkout's modules alone.
    done = subprocess.run([sys.executable, "-I", "-B", "-c", CHECKED_BUILD, str(host), str(macos),
                           str(Path(prefix).resolve()), str(root.resolve()), str((work / "proof").resolve())],
                          stdin=subprocess.DEVNULL, timeout=7200)
    program = work / "proof/program"
    if done.returncode == NO_VERDICT:
        raise ProofError("no verdict: the proof checker refused the module; its messages are above")
    if done.returncode or not program.is_file():
        raise ValueError("the module was proved, but its program couldn't be built")
    program.chmod(0o755)
    return program


NO_VERDICT = 3
CHECKED_BUILD = """
import pathlib, subprocess, sys
host, macos, prefix, root, work = map(pathlib.Path, sys.argv[1:])
sys.path[:0] = [str(host), str(macos)]
import cross
from proof import verify
from proof_cache import directory
share = prefix / 'share/rattle'
host_tool, linker = prefix / 'bin/rattle-host', prefix / 'bin/rattle-native'
crates = [(n, share / 'library' / n / 'src/lib.rt', d) for n, d in cross.LIBRARY.items()]
crates.append(('app', root, ['core', 'std']))
# A newer kit's linker takes the executable that the verdict itself compiled.
native = linker.is_file() and b'--image' in linker.read_bytes()
try:
    verify(host_tool, share, crates, work, cache=directory(), executable='image.elf' if native else None)
except subprocess.CalledProcessError:
    sys.exit(3)
if native:
    subprocess.run([linker, '--image', work / 'image.elf', '-o', work / 'program'], cwd=work, check=True)
else:
    args = [host_tool, 'build', '--unproved', '--threads', '4', '--target', 'aarch64-macos',
            '--library-crates', ','.join(cross.LIBRARY), '--crate-name', 'app', '--output', work / 'image.s']
    args += [name + '=' + ','.join([str(path), *deps]) for name, path, deps in crates]
    subprocess.run(args, cwd=work, check=True)
    cross.check_image(work / 'image.s')
    subprocess.run(['/bin/sh', cross.LINK, work / 'image.s', work / 'program'], cwd=work, check=True)
"""


def _build(raw, api, work, prefix, driver):
    if api.get("checked"):
        return _checked(raw, api, work, prefix)
    if api.get("backend") == "llvm-u32":
        from . import _llvm
        return _llvm.build(raw, api, work)
    from ._kit import resolve
    prefix, driver = resolve(prefix, driver)
    root = _write(raw, api, work / "sources")
    program = work / "module"
    env = dict(os.environ)
    if int((platform.mac_ver()[0] or "0").split(".")[0]) >= 26:
        # Else the program and its wheel are for this Mac's version and later.
        env.setdefault("MACOSX_DEPLOYMENT_TARGET", "26.0")
    subprocess.run([sys.executable, "-B", str(driver), str(prefix), str(root), "-o", str(program)],
                   stdin=subprocess.DEVNULL, check=True, timeout=1800, env=env)
    return program


def _mode(llvm, prefix, driver, executable, checked):
    if not isinstance(checked, bool):
        raise TypeError("checked must be True or False")
    if checked and (llvm or driver is not None or executable is not None):
        raise ValueError("a checked build proves and builds the source itself")
    if not isinstance(llvm, bool):
        raise TypeError("llvm must be True or False")
    if llvm and any(x is not None for x in (prefix, driver, executable)):
        raise ValueError("LLVM mode cannot use a bootstrap prefix, driver or executable")
    if executable is not None and (prefix is not None or driver is not None):
        raise ValueError("choose a compiler or a prelinked program")


def _populate(module, source, *, prefix=None, driver=None, executable=None, timeout=5, llvm=False,
              checked=False):
    _mode(llvm, prefix, driver, executable, checked)
    path, raw, api = _read(source, llvm=llvm, checked=checked)
    work = tempfile.TemporaryDirectory(prefix="rattle-py-")
    try:
        if executable is None:
            program = _build(raw, api, Path(work.name), prefix, driver)
        else:
            program = Path(work.name) / "module"
            program.write_bytes(Path(executable).read_bytes())
            program.chmod(0o700)
        if llvm:
            _platform(program)
        populate(module.__dict__, program, api, timeout)
        lifetime = _Lifetime()
        weakref.finalize(lifetime, work.cleanup)
        # A caller may retain a function after releasing the module.
        for name in api["functions"]:
            module.__dict__[name].__rattle_work__ = lifetime
        module.__file__ = str(path)
        return module
    except BaseException:
        work.cleanup()
        raise


def load(source, **options):
    """Return a Python module backed by isolated native program calls."""
    return _populate(types.ModuleType(Path(source).stem), source, **options)


def load_native(directory, *, in_process=False):
    """Call a trusted library/python package directly. A crash can terminate Python."""
    if in_process is not True:
        raise ValueError("pass in_process=True to accept that a guest crash can end Python")
    folder = Path(directory).resolve(strict=True)
    metadata = folder / "api.json"
    if not metadata.is_file():
        raise ValueError("expected a native package containing api.json")
    # Use the bridge's binder. Never import __init__.py or calls.py from the supplied directory.
    binder = Path(__file__).with_name("_native.py")
    if not binder.is_file():
        binder = Path(__file__).resolve().parents[2] / "library/python/calls.py"
        if not binder.is_file() or not (binder.parent / "package.py").is_file():
            raise ImportError("build the bridge wheel with macos/library/python present")
    spec = importlib.util.spec_from_file_location("rattle_py._native", binder)
    calls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(calls)
    module = types.ModuleType(folder.name)
    module.__file__ = str(metadata)
    calls.bind(module.__dict__)
    return module


class _RattleModules(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, path, options):
        self.path, self.options = Path(path).resolve(strict=True), options

    def find_spec(self, fullname, path, target=None):
        if path is not None or not NAME.fullmatch(fullname):
            return None
        file = self.path / (fullname + ".rt")
        if file.is_file() and not file.is_symlink():
            return importlib.util.spec_from_loader(fullname, self, origin=str(file))
        return None

    def exec_module(self, module):
        _populate(module, module.__spec__.origin, **self.options)


@contextmanager
def imports(directory, **options):
    """Enable .rt imports from this one trusted directory after normal Python resolution."""
    loader = _RattleModules(directory, options)
    sys.meta_path.append(loader)
    try:
        yield
    finally:
        sys.meta_path.remove(loader)


def _platform(program):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("native wheels require Apple Silicon")
    with program.open("rb") as source:
        header = source.read(32)
        if len(header) != 32:
            raise ValueError("missing Mach-O header")
        magic, cpu, _, kind, count, size, _, _ = struct.unpack("<8I", header)
        if (magic, cpu, kind) != (0xfeedfacf, 0x100000c, 2):
            raise ValueError("expected a thin arm64 Mach-O executable")
        if size > 16 * 1024 * 1024:
            raise ValueError("oversized load commands")
        commands = source.read(size)
    at, version = 0, None
    for _ in range(count):
        if at + 8 > len(commands):
            raise ValueError("truncated load commands")
        cmd, length = struct.unpack_from("<II", commands, at)
        if length < 8 or at + length > len(commands):
            raise ValueError("malformed load command")
        if cmd == 0x32 and length >= 24:
            target, version = struct.unpack_from("<II", commands, at + 8)
            if target != 1:
                raise ValueError("expected a macOS executable")
        at += length
    if not version or at != size:
        raise ValueError("missing deployment target")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(program)], check=True)
    deps = subprocess.check_output(["/usr/bin/otool", "-L", str(program)], text=True)
    for dep in deps.splitlines()[1:]:
        if not dep.strip().startswith(("/usr/lib/", "/System/Library/")):
            raise ValueError("native wheel has a non-system library dependency")
    major = version >> 16
    if version & 65535:
        # pip's macOS 11+ compatibility tags use major versions only.
        major += 1
    return f"macosx_{max(11, major)}_0_arm64"


def wheel(source, output, *, executable=None, prefix=None, driver=None, timeout=5, llvm=False,
          checked=False):
    """Build an independent arm64 wheel using bootstrap, prelinked or explicit LLVM mode."""
    from ._wheel import write_wheel
    _mode(llvm, prefix, driver, executable, checked)
    path, raw, api = _read(source, llvm=llvm, checked=checked)
    package = path.stem
    if not re.fullmatch(r"[a-z][a-z0-9_]*", package) or package.endswith("_") or "__" in package:
        raise SignatureError("use a lowercase Python module name with single internal underscores")
    with tempfile.TemporaryDirectory(prefix="rattle-wheel-") as tmp:
        if executable is None:
            program = _build(raw, api, Path(tmp), prefix, driver)
        else:
            program = Path(tmp) / "module"
            program.write_bytes(Path(executable).read_bytes())
            program.chmod(0o755)
        tag = _platform(program)
        populate({"__name__": package}, program, api, timeout)
        init = ('from pathlib import Path as _Path\n'
                'from .runtime import populate as _populate\n'
                f'_populate(globals(), _Path(__file__).with_name("_program"), {api!r}, {timeout!r})\n')
        files = {
            f"{package}/__init__.py": (init.encode(), 0o644),
            f"{package}/runtime.py": (Path(__file__).with_name("runtime.py").read_bytes(), 0o644),
            f"{package}/_program": (program.read_bytes(), 0o755),
        }
        return write_wheel(output, package, tag, files)
