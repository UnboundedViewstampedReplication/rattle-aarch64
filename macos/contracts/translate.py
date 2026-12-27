# SPDX-License-Identifier: Apache-2.0
"""Parse a bounded, pure Boolean Rattle library and construct a core AnTT proof."""
from dataclasses import dataclass
from itertools import product
import re

MAX_BYTES = 8192
NAME = "Contract.post"
# Keep the grammar independent of user-defined symbols and macro expansion.
TOKEN = re.compile(r"[ \t\n]+|[a-z][a-z_0-9]*|->|&&|\|\||[#!(){}:,≡\[\]]")
CONSTANTS = {"true": "high", "false": "low"}
DECLARATIONS = """data Bit : Type 0 where
  low : Bit
  high : Bit

data Same : Bit → Bit → Type 0 where
  reflexive : (a : Bit) → Same a a

choose : Bit → Bit → Bit → Bit
choose = λ c t f. elim Bit {0} (λ _. Bit) f t c

"""


def tokens(text):
    at = 0
    # Deliberately allow only a file header. Slash comments cannot hide terms.
    if text.startswith("// SPDX-License-Identifier: Apache-2.0\n"):
        at = text.index("\n")
    while at < len(text):
        found = TOKEN.match(text, at)
        if not found:
            raise ValueError(f"unsupported character at offset {at}")
        if not found[0].isspace():
            yield found[0], found.span()
        at = found.end()


class Parser:
    def __init__(self, source):
        if not 0 < len(source) <= MAX_BYTES:
            raise ValueError(f"expected 1 to {MAX_BYTES} bytes")
        self.text = source.decode("utf-8")
        self.words = list(tokens(self.text))
        if len(self.words) > 160:
            raise ValueError("the Boolean subset allows at most 160 tokens")
        self.i = 0
        self.names = []

    def next_is(self, word):
        return self.i < len(self.words) and self.words[self.i][0] == word

    def take(self, *expected):
        if self.i == len(self.words):
            raise ValueError("unexpected end of Boolean contract")
        word, span = self.words[self.i]
        if expected and word not in expected:
            raise ValueError(f"expected {' or '.join(expected)} at offset {span[0]}, got {word}")
        self.i += 1
        return word

    def expect(self, *words):
        for word in words:
            self.take(word)

    def atom(self):
        return self.take(*self.names, *CONSTANTS)

    def primary(self):
        if self.next_is("!"):
            self.take("!")
            return ("!", self.primary())
        if self.next_is("("):
            self.take("(")
            term = self.expr()
            self.take(")")
            return term
        return self.atom()

    def conjunction(self):
        term = self.primary()
        while self.next_is("&&"):
            self.take("&&")
            term = ("&&", term, self.primary())
        return term

    def expr(self, conditional=True):
        if conditional and self.next_is("if"):
            self.take("if")
            condition = self.expr(conditional=False)
            yes = self.block()
            self.take("else")
            return ("if", condition, yes, self.block())
        term = self.conjunction()
        while self.next_is("||"):
            self.take("||")
            term = ("||", term, self.conjunction())
        return term

    def block(self):
        self.take("{")
        term = self.expr()
        self.take("}")
        return term

    def parse(self):
        self.expect("#", "[", "total", "]", "pub", "fn")
        name = self.take()
        if not re.fullmatch("bit_[a-z][a-z_0-9]{0,35}", name):
            raise ValueError("expected a function name such as bit_relay")
        self.take("(")
        for arg in ("x", "y", "z"):
            self.expect(arg, ":", "bool")
            self.names.append(arg)
            if arg == "z" or not self.next_is(","):
                break
            self.take(",")
        self.expect(")", "->", "bool", "ensures", "{", "result", "≡")
        start, stop = self.words[self.i - 1][1]
        if (stop == len(self.text) or not self.text[start - 1].isspace()
                or not self.text[stop].isspace()):
            raise ValueError("use whitespace around ≡ in the postcondition")
        claim = self.atom()
        span = self.words[self.i - 1][1]
        self.take("}")
        body = self.block()
        if self.i != len(self.words):
            raise ValueError("expected exactly one total Boolean function")
        return Contract(name, tuple(self.names), body, claim, span)


def render(expr):
    if isinstance(expr, str):
        return CONSTANTS.get(expr, expr)
    op, *parts = expr
    first, *rest = map(render, parts)
    if op == "!":
        yes, no = "low", "high"
    elif op == "&&":
        yes, no = rest[0], "low"
    elif op == "||":
        yes, no = "high", rest[0]
    else:
        yes, no = rest
    return f"(choose {first} {yes} {no})"


def evaluate(expr, values):
    if isinstance(expr, str):
        return values[expr]
    op, *parts = expr
    first = evaluate(parts[0], values)
    if op == "!":
        return not first
    if op == "&&":
        return first and evaluate(parts[1], values)
    if op == "||":
        return first or evaluate(parts[1], values)
    return evaluate(parts[1 if first else 2], values)


@dataclass(frozen=True)
class Contract:
    name: str
    args: tuple
    body: object
    claim: str
    span: tuple

    def table(self):
        for bits in product((False, True), repeat=len(self.args)):
            values = dict(zip(self.args, bits), false=False, true=True)
            yield bits, evaluate(self.body, values), values[self.claim]

    def statement(self, known=()):
        """Specialize earlier binders and quantify over the remaining ones."""
        args = known + self.args[len(known):]
        claim = dict(zip(self.args, args), **CONSTANTS)[self.claim]
        prefix = "".join(f"({a} : Bit) → " for a in self.args[len(known):])
        return f"{prefix}Same (computed {' '.join(args)}) {claim}"

    def proof(self, known=()):
        # Each leaf proposes reflexivity on the actual computed value.
        # The kernel must reduce it to the value demanded by the contract.
        if len(known) == len(self.args):
            return f"reflexive (computed {' '.join(known)})"
        arg = self.args[len(known)]
        motive = self.statement((*known, arg))
        low = self.proof((*known, "low"))
        high = self.proof((*known, "high"))
        return f"elim Bit {{0}} (λ {arg}. {motive}) ({low}) ({high})"

    def core(self):
        types = "Bit → " * len(self.args)
        return (DECLARATIONS + f"computed : {types}Bit\n"
                f"computed = λ {' '.join(self.args)}. {render(self.body)}\n\n"
                f'"{NAME}" : {self.statement()}\n"{NAME}" = {self.proof()}\n')

    def control(self, source):
        text = source.decode()
        start, stop = self.span
        other = "false" if self.claim == "true" else "true"
        bad = Parser((text[:start] + other + text[stop:]).encode()).parse()
        if bad.body != self.body or not any(a != b for _, a, b in bad.table()):
            raise ValueError("failed to construct a false control")
        return bad

    def harness(self):
        lines = ["#[unconfined]", "fn main() -> u8 {"]
        expected = []
        for bits, _, desired in self.table():
            arguments = ", ".join(str(bit).lower() for bit in bits)
            lines.append(f'    println!("{{}}", logic::{self.name}({arguments}));')
            expected.append(str(desired).lower())
        lines += ["    0", "}"]
        return "\n".join(lines) + "\n", ("\n".join(expected) + "\n").encode()
