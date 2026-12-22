#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Turns table listings into GNU assembler text, so that they can be assembled and run.

    to_gas.py LISTINGS.rt [STUBS.rt FORMAT.rt] > tables.s

LISTINGS.rt is what `generate.sh` writes: `pub const GROUP_n: &[&[Line]]`, each line a constructor of
the crate's `Line` and `a64_assembler::Instruction`. This reads the printed text on its own, so a
mistake in the printer shows up here. With STUBS.rt and FORMAT.rt it adds `_table_read_variant` and
`_table_write_tag` too, which are written by hand.

Symbols: `_table_N` is listing N, `_table_built_in` the constants, `_settings` the cache's start and size,
and `_overflow` the routine that aborts. The test program defines the last three.
"""

import re
import sys

TOKEN = re.compile(r"\s*(0x[0-9A-Fa-f]+|\d+|[A-Za-z_][A-Za-z_0-9]*|::|[(){}\[\],:&;=<>!*+\-])")


def tokens(text):
    text = re.sub(r"//[^\n]*", "", text)
    out, at = [], 0
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            if text[at:].strip() == "":
                break
            raise SystemExit("cannot read at: " + text[at:at + 40])
        out.append(m.group(1))
        at = m.end()
    return out


class Parser:
    def __init__(self, toks):
        self.toks, self.at = toks, 0

    def peek(self):
        return self.toks[self.at] if self.at < len(self.toks) else None

    def take(self, expected=None):
        tok = self.toks[self.at]
        if expected is not None and tok != expected:
            raise SystemExit("expected %r, found %r at %d: %s" % (expected, tok, self.at, " ".join(self.toks[self.at - 5:self.at + 5])))
        self.at += 1
        return tok

    def expression(self):
        left = self.cast()
        while self.peek() in ("+", "-"):
            op = self.take()
            right = self.cast()
            left = ("sum", op, left, right)
        return left

    def cast(self):
        value = self.primary()
        while self.peek() == "as":
            self.take()
            self.take()
        return value

    def primary(self):
        tok = self.peek()
        if tok == "&":
            self.take()
            return self.primary()
        if tok == "[":
            self.take()
            items = []
            while self.peek() != "]":
                items.append(self.expression())
                if self.peek() == ",":
                    self.take()
            self.take("]")
            return ("list", items)
        if tok == "-":
            self.take()
            return ("neg", self.primary())
        if tok[0].isdigit():
            self.take()
            return int(tok, 0)
        name = self.take()
        if self.peek() == "(":
            self.take()
            args = []
            while self.peek() != ")":
                args.append(self.expression())
                if self.peek() == ",":
                    self.take()
            self.take(")")
            return ("call", name, args)
        if self.peek() == "{":
            self.take()
            fields = {}
            while self.peek() != "}":
                field = self.take()
                self.take(":")
                fields[field] = self.expression()
                if self.peek() == ",":
                    self.take()
            self.take("}")
            return ("struct", name, fields)
        return ("id", name)


def constants(text):
    """The `const NAME: TYPE = EXPR;` items of a file, as expressions. The first of a name wins."""
    text = re.sub(r"//[^\n]*", "", text)
    found = {}
    for m in re.finditer(r"\bconst\s+(\w+)\s*:\s*[^=;]+=\s*([^;]+);", text):
        parser = Parser(tokens(m.group(2)))
        found.setdefault(m.group(1), parser.expression())
    return found


def evaluate(node, env):
    """Numbers, identifiers that name constants, and constructors with evaluated arguments."""
    if isinstance(node, int):
        return node
    kind = node[0]
    if kind == "id":
        return evaluate(env[node[1]], env) if node[1] in env else node[1]
    if kind == "neg":
        return -evaluate(node[1], env)
    if kind == "sum":
        a, b = evaluate(node[2], env), evaluate(node[3], env)
        return a + b if node[1] == "+" else a - b
    if kind == "list":
        return [evaluate(item, env) for item in node[1]]
    if kind == "call":
        return (node[1], [evaluate(arg, env) for arg in node[2]])
    if kind == "struct":
        return (node[1], {field: evaluate(value, env) for field, value in node[2].items()})
    raise SystemExit("cannot evaluate %r" % (node,))


def register(r, zero=False):
    if r == "Zr":
        return "xzr"
    if r == "Sp":
        return "xzr" if zero else "sp"
    assert r[0] == "X", r
    return "x" + r[1:]


def narrow(r, width):
    if width == "Bits64":
        return register(r)
    return "wzr" if r == "Zr" else "w" + r[1:]


CONDITIONS = {
    "Equal": "eq", "NotEqual": "ne", "AboveOrEqual": "hs", "Below": "lo", "Above": "hi",
    "BelowOrEqual": "ls", "GreaterOrEqual": "ge", "Less": "lt", "Greater": "gt", "LessOrEqual": "le",
}
ALU = {"Add": "add", "AddFlags": "adds", "Sub": "sub", "SubFlags": "subs", "And": "and",
       "AndFlags": "ands", "Or": "orr", "Xor": "eor"}


def address(a):
    assert a[0] == "Address"
    base, offset = a[1]["base"], a[1]["offset"]
    return "[%s, #%d]" % (register(base), offset) if offset else "[%s]" % register(base)


def instruction(i):
    name, args = i if isinstance(i, tuple) else (i, [])
    if name == "MovZero":
        r, half, place = args
        return "movz %s, #%d%s" % (register(r), half, ", lsl #%d" % (16 * place) if place else "")
    if name == "MovKeep":
        r, half, place = args
        return "movk %s, #%d%s" % (register(r), half, ", lsl #%d" % (16 * place) if place else "")
    if name == "MovNot":
        r, half, place = args
        return "movn %s, #%d%s" % (register(r), half, ", lsl #%d" % (16 * place) if place else "")
    if name == "Mov":
        return "mov %s, %s" % (register(args[0]), register(args[1]))
    if name == "Alu":
        op, d, n, m = args
        return "%s %s, %s, %s" % (ALU[op], register(d, True), register(n, True), register(m, True))
    if name == "AluImm":
        op, d, n, k, shifted = args
        flags = op.endswith("Flags")
        return "%s %s, %s, #%d%s" % (ALU[op], register(d, flags), register(n), k, ", lsl #12" if shifted == "true" else "")
    if name == "ShiftImm":
        op, d, n, bits = args
        mnemonic = {"Left": "lsl", "Right": "lsr", "RightSigned": "asr", "Rotate": "ror"}[op]
        return "%s %s, %s, #%d" % (mnemonic, register(d), register(n), bits)
    if name == "Mul":
        op, d, n, m = args
        mnemonic = {"Multiply": "mul", "Divide": "udiv", "DivideSigned": "sdiv"}[op]
        return "%s %s, %s, %s" % (mnemonic, register(d), register(n), register(m))
    if name == "MulSub":
        return "msub " + ", ".join(register(r) for r in args)
    if name == "Select":
        c, d, n, m = args
        return "csel %s, %s, %s, %s" % (register(d), register(n), register(m), CONDITIONS[c])
    if name in ("Load", "Store"):
        if name == "Load":
            width, t, a = args
        else:
            width, a, t = args
        suffix = {"Bits8": "b", "Bits16": "h", "Bits32": "", "Bits64": ""}[width]
        return "%s%s %s, %s" % ("ldr" if name == "Load" else "str", suffix, narrow(t, width), address(a))
    if name == "LoadAcquire":
        width, t, a = args
        assert width == "Bits64"
        return "ldar %s, %s" % (register(t), address(a))
    if name == "Atomic":
        op, width, s, t, a = args
        assert op == "CompareSwap" and width == "Bits64", (op, width)
        return "casal %s, %s, %s" % (register(s), register(t), address(a))
    if name == "Ret":
        return "ret"
    raise SystemExit("an instruction that this doesn't know: %r" % (i,))


def line(node, listing, limit):
    name, args = node if isinstance(node, tuple) else (node, [])
    if name == "Emit":
        return [instruction(args[0])]
    if name == "Bind":
        return [".L%s_%d:" % (listing, args[0])]
    if name == "Fail":
        return ["b _overflow"]
    if name == "FindSettings":
        return ["adrp %s, _settings" % register(args[0]), "add %s, %s, :lo12:_settings" % (register(args[0]), register(args[0]))]
    if name == "FindOverflow":
        return ["adrp %s, _overflow" % register(args[0]), "add %s, %s, :lo12:_overflow" % (register(args[0]), register(args[0]))]
    if name == "LoadLimit":
        return ["mov %s, #%d" % (register(args[0]), limit)]
    if name == "Refer":
        op, index = args
        target = "_table_built_in" if index == 253 else "_table_%d" % index
        if op == "Branch":
            return ["b " + target]
        if op == "BranchLink":
            return ["bl " + target]
        if op[0] == "LoadAddress":
            r = register(op[1][0])
            return ["adrp %s, %s" % (r, target), "add %s, %s, :lo12:%s" % (r, r, target)]
    if name == "Goto":
        op, number = args
        label = ".L%s_%d" % (listing, number)
        if op == "Branch":
            return ["b " + label]
        if op[0] == "BranchIf":
            return ["b.%s %s" % (CONDITIONS[op[1][0]], label)]
        if op[0] == "BranchIfZero":
            return ["cbz %s, %s" % (register(op[1][0]), label)]
        if op[0] == "BranchIfNonzero":
            return ["cbnz %s, %s" % (register(op[1][0]), label)]
    raise SystemExit("a line that this doesn't know: %r" % (node,))


def listing_text(symbol, lines, limit):
    out = ["    .balign 4", "    .global %s" % symbol, "    .type %s, %%function" % symbol, "%s:" % symbol]
    for node in lines:
        for text in line(node, symbol, limit):
            out.append(text if text.endswith(":") else "    " + text)
    out.append("    .size %s, .-%s" % (symbol, symbol))
    return out


def main():
    listings = sys.argv[1]
    printed = open(listings).read()
    # What follows the file's header is the printed text.
    listed = constants(printed[printed.index("pub const COUNT"):])
    listed["BUILT_IN"] = 253
    env = listed
    count = evaluate(env["COUNT"], env)
    limit = 64
    out = ["    .arch armv8.1-a", "    .text"]
    groups = [name for name in env if re.fullmatch(r"GROUP_\d+", name)]
    index = 0
    for group in sorted(groups, key=lambda g: int(g[6:])):
        for lines in evaluate(env[group], env):
            if index < count:
                out += listing_text("_table_%d" % index, lines, limit)
            index += 1
    assert index >= count
    if len(sys.argv) > 3:
        stubs = constants(open(sys.argv[2]).read())
        format_constants = constants(open(sys.argv[3]).read())
        stub_env = {**format_constants, **stubs}
        for name, symbol in (("READ_VARIANT", "_table_read_variant"), ("WRITE_TAG", "_table_write_tag")):
            out += listing_text(symbol, evaluate(stub_env[name], stub_env), limit)
    out += ["    .data", "    .balign 8", "    .global _table_addresses", "_table_addresses:"]
    out += ["    .quad _table_%d" % i for i in range(count)]
    out += ["    .section .rodata", "    .balign 8", "    .global _table_built_in", "_table_built_in:"]
    built_in = evaluate(listed["BUILT_IN_BYTES"], listed)
    out += ["    .byte " + ", ".join(str(b) for b in built_in[i:i + 32]) for i in range(0, len(built_in), 32)]
    print("\n".join(out))


main()
