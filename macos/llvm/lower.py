# SPDX-License-Identifier: Apache-2.0
"""Lower a closed, total u32 expression language from Rattle's Rust dialect to LLVM IR."""
import re

TOKEN = re.compile(r"\s+|//[^\n]*|[0-9]+u32|[A-Za-z_][A-Za-z_0-9]*|->|==|!=|<=|>=|<<|>>|[(){}:;.=^&|<>]")
METHODS = {"wrapping_add": "add", "wrapping_sub": "sub", "wrapping_mul": "mul"}
BINARY = {"|": (1, "or"), "^": (2, "xor"), "&": (3, "and"),
          "<<": (4, "shl"), ">>": (4, "lshr")}
CMP = {"==": "eq", "!=": "ne", "<": "ult", ">": "ugt", "<=": "ule", ">=": "uge"}
MAX = (1 << 32) - 1
ATTRIBUTE = "#![dialect(Rust)]"
RESERVED = set(("as async await break const continue crate dyn else enum extern false fn for "
                "ghost if impl in let loop match mod move mut pub ref return self static struct "
                "super trait true type u32 unsafe use where while").split())


def body(source):
    if not source.isascii() or len(source) > 32768 or "\x00" in source:
        raise ValueError("expected at most 32 KiB of ASCII source")
    lines = source.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.strip() and not line.lstrip().startswith("//"):
            if line.strip() == ATTRIBUTE:
                # The reference compiler sees the same text apart from this attribute.
                return "".join(lines[:i] + lines[i + 1:])
            break
    raise ValueError("expected a Rattle .rt root with #![dialect(Rust)]")


def tokens(text):
    at = 0
    words = []
    while at < len(text):
        found = TOKEN.match(text, at)
        if not found:
            raise ValueError(f"unsupported syntax at byte {at}")
        word = found.group()
        if not word.isspace() and not word.startswith("//"):
            words.append(word)
        if len(words) > 512:
            raise ValueError("more than 512 tokens")
        at = found.end()
    return words


def literal(word):
    if not re.fullmatch(r"[0-9]{1,10}u32", word) or int(word[:-3]) > MAX:
        raise ValueError("expected a decimal u32 literal with a u32 suffix")
    return int(word[:-3])


class Lower:
    def __init__(self, source):
        self.words = tokens(body(source))
        self.at = 0
        self.names = {"x": "%arg"}
        self.instructions = []

    def next(self):
        return self.words[self.at] if self.at < len(self.words) else ""

    def take(self, expected=None):
        word = self.next()
        if not word or (expected and word != expected):
            raise ValueError(f"expected {expected or 'a token'} at word {self.at + 1}, got {word!r}")
        self.at += 1
        return word

    def emit(self, inst):
        name = f"%v{len(self.instructions)}"
        self.instructions.append(f"  {name} = {inst}")
        return name

    def expression(self, minimum=1, depth=0):
        if depth > 48:
            raise ValueError("expression nesting limit")
        word = self.take()
        if word == "(":
            result = self.expression(depth=depth + 1)
            self.take(")")
        elif word in self.names:
            result = self.names[word]
        else:
            result = str(literal(word))
        while self.next() == ".":
            self.take()
            method = self.take()
            if method not in METHODS:
                raise ValueError("unsupported operation " + method)
            self.take("(")
            arg = self.expression(depth=depth + 1)
            self.take(")")
            # Ordinary LLVM integer operations wrap. No nsw or nuw assumptions.
            result = self.emit(f"{METHODS[method]} i32 {result}, {arg}")
        while self.next() in BINARY:
            prec, opcode = BINARY[self.next()]
            if prec < minimum:
                break
            self.take()
            if opcode in ("shl", "lshr"):
                count = literal(self.take())
                if count >= 32 or self.next() == ".":
                    raise ValueError("a shift count must be a literal from 0 to 31")
                rhs = str(count)
            else:
                rhs = self.expression(prec + 1, depth + 1)
            result = self.emit(f"{opcode} i32 {result}, {rhs}")
        return result

    def alternative(self):
        self.take("{")
        value = self.expression()
        self.take("}")
        return value

    def lower(self):
        for word in "fn evaluate ( x : u32 ) -> u32 {".split():
            self.take(word)
        while self.next() == "let":
            self.take()
            name = self.take()
            if (not re.fullmatch("[a-z][a-z0-9_]*", name) or name in self.names
                    or name in RESERVED):
                raise ValueError("expected a new lower-case binding")
            self.take("=")
            self.names[name] = self.expression()
            self.take(";")
        if self.next() == "if":
            self.take()
            lhs = self.expression()
            test = self.take()
            if test not in CMP:
                raise ValueError("expected an unsigned comparison")
            rhs = self.expression()
            cond = self.emit(f"icmp {CMP[test]} i32 {lhs}, {rhs}")
            yes = self.alternative()
            self.take("else")
            no = self.alternative()
            # Both arms are pure, have bounded shifts and cannot trap.
            result = self.emit(f"select i1 {cond}, i32 {yes}, i32 {no}")
        else:
            result = self.expression()
        self.take("}")
        if self.next():
            raise ValueError("only one evaluate function is supported")
        return "\n".join(["define i32 @rat_eval(i32 %arg) {", "entry:", *self.instructions,
                          f"  ret i32 {result}", "}", ""])
