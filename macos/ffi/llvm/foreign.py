# SPDX-License-Identifier: Apache-2.0
"""Parse a bounded Rattle FFI subset. Only the arithmetic goes through Lower.expression."""
from dataclasses import dataclass
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "llvm"))
import lower

TOKEN = re.compile(r'"(?:C|Rust|[a-z][a-z0-9_]*)"|[,\[\]#]|' + lower.TOKEN.pattern)
RESERVED = lower.RESERVED | set(("abstract become box do final gen macro override priv safe "
                                 "try typeof unsized virtual yield union rat_callback").split())
WORD = "u32"
CALLBACK = 'extern "C" fn(u32) -> u32'
IR = {WORD: "i32", CALLBACK: "ptr"}
C = {WORD: "uint32_t", CALLBACK: "rat_callback"}


def tokens(source):
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", source):
        raise ValueError("use ASCII with spaces, tabs and LF")
    text = lower.body(source)
    words = []
    pos = 0
    while pos < len(text):
        found = TOKEN.match(text, pos)
        if not found:
            raise ValueError(f"unsupported syntax at offset {pos}")
        token = found[0]
        if not token.isspace() and not token.startswith("//"):
            words.append(token)
        if len(words) > 1024:
            raise ValueError("too many tokens")
        pos = found.end()
    return words


def identifier(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) or name in RESERVED:
        raise ValueError(f"invalid name {name!r}")
    return name


@dataclass(frozen=True)
class Signature:
    name: str
    args: tuple

    def types(self):
        return tuple(t for _, t in self.args)

    def prototype(self):
        args = ", ".join(C[t] for t in self.types())
        return f"uint32_t {self.name}({args});"

    def rust(self):
        args = ", ".join(f"{n}: {t}" for n, t in self.args)
        return f"pub fn {self.name}({args}) -> u32;"

    def declare(self):
        args = ", ".join(IR[t] for t in self.types())
        return f"declare i32 @{self.name}({args})"


class Module(lower.Lower):
    def __init__(self, source):
        self.words = tokens(source)
        self.at = 0
        self.functions = {}
        self.c = []
        self.crate = None
        self.rust = []
        self.exports = []
        self.definitions = []
        if self.next() == "unsafe":
            self.expect('unsafe extern "C" {')
            while self.next() == "safe":
                self.take()
                self.c.append(self.signature("c_"))
                self.take(";")
            self.take("}")
            if not self.c:
                raise ValueError("empty C import block")
        if self.words[self.at:self.at + 3] == ["#", "[", "rust_path"]:
            self.expect("# [ rust_path =")
            self.crate = self.path()
            self.expect('] extern "Rust" {')
            while self.next() == "#":
                self.expect("# [ rust_name =")
                target = self.path()
                self.take("]")
                signature = self.signature("rust_")
                if CALLBACK in signature.types():
                    raise ValueError("Rust imports take u32 values only")
                self.rust.append((signature, target))
                self.take(";")
            self.take("}")
            if not self.rust:
                raise ValueError("empty Rust import block")
        while self.next():
            self.expect('# [ unsafe ( no_mangle ) ] pub extern "C"')
            signature = self.signature("rat_")
            self.definition(signature)
            self.exports.append(signature)
        if not self.exports:
            raise ValueError("expected at least one Rattle export")

    def expect(self, pattern):
        for word in pattern.split():
            self.take(word)

    def path(self):
        name = self.take()
        if not name.startswith('"'):
            raise ValueError("expected one quoted Rust name")
        return identifier(name[1:-1])

    def signature(self, prefix):
        self.take("fn")
        name = identifier(self.take())
        if not name.startswith(prefix) or name in self.functions:
            raise ValueError(f"expected a distinct {prefix}... function")
        self.take("(")
        args = {}
        while True:
            param = identifier(self.take())
            if param in args or len(args) == 4:
                raise ValueError("expected 1 to 4 distinct parameters")
            self.take(":")
            if self.next() == WORD:
                self.take()
                args[param] = WORD
            else:
                self.expect('extern "C" fn ( u32 ) -> u32')
                args[param] = CALLBACK
            if self.next() != ",":
                break
            self.take()
        self.expect(") -> u32")
        signature = Signature(name, tuple(args.items()))
        self.functions[name] = signature
        return signature

    def call(self):
        name = self.take()
        if name in self.callbacks:
            callee, types = self.callbacks[name], (WORD,)
        elif name in self.functions and name not in self.names:
            callee, types = "@" + name, self.functions[name].types()
        else:
            raise ValueError(f"invalid callee {name}")
        self.take("(")
        values = []
        for i, t in enumerate(types):
            if i:
                self.take(",")
            if t == WORD:
                value = self.expression()
            else:
                arg = self.take()
                if arg in self.callbacks:
                    value = self.callbacks[arg]
                elif any(s.name == arg and s.types() == (WORD,) for s in self.exports):
                    value = "@" + arg
                else:
                    raise ValueError(f"expected a unary u32 callback, got {arg!r}")
            values.append(f"{IR[t]} {value}")
        self.take(")")
        return self.emit(f"call i32 {callee}({', '.join(values)})")

    def value(self):
        if self.next() in self.functions or self.next() in self.callbacks:
            if self.next() == self.current:
                raise ValueError("recursive calls are unsupported")
            return self.call()
        return self.expression()

    def definition(self, signature):
        self.names, self.callbacks, self.instructions = {}, {}, []
        self.current = signature.name
        params = []
        for i, (name, t) in enumerate(signature.args):
            if name in self.functions:
                raise ValueError("argument shadows a function")
            ref = f"%a{i}"
            params.append(f"{IR[t]} {ref}")
            (self.names if t == WORD else self.callbacks)[name] = ref
        self.take("{")
        while self.next() == "let":
            self.take()
            name = identifier(self.take())
            if name in self.names or name in self.callbacks or name in self.functions:
                raise ValueError("shadowing is unsupported")
            self.take("=")
            self.names[name] = self.value()
            self.take(";")
        result = self.value()
        self.take("}")
        self.definitions.extend([f"define i32 @{signature.name}({', '.join(params)}) {{",
                                 "entry:", *self.instructions, f"  ret i32 {result}", "}", ""])

    def lower(self):
        imports = self.c + [s for s, _ in self.rust]
        return "\n".join([*(s.declare() for s in imports), "", *self.definitions])

    def header(self):
        return "\n".join(["#pragma once", "#include <stdint.h>",
                          "typedef uint32_t (*rat_callback)(uint32_t);",
                          *(s.prototype() for s in self.c + self.exports), ""])

    def bindings(self):
        return "\n".join(['unsafe extern "C" {', *("    " + s.rust() for s in self.exports),
                          "}", ""])

    def shims(self):
        # The Rust compiler checks each real Rust signature against the declaration.
        lines = []
        for sig, target in self.rust:
            names = ", ".join(n for n, _ in sig.args)
            types = ", ".join(sig.types())
            args = ", ".join(f"{n}: {t}" for n, t in sig.args)
            lines += ["#[unsafe(no_mangle)]",
                      f'pub extern "C" fn {sig.name}({args}) -> u32 {{',
                      f"    let _checked: fn({types}) -> u32 = ::{self.crate}::{target};",
                      f"    _checked({names})", "}", ""]
        return "\n".join(lines)
