#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""gen.py SEED [FUNCTIONS]: a random Rattle program on stdout, or with `--expected` what it has to print.

Every construct is made twice at once, as Rattle text and as the Python that computes it, so what a program
has to print comes from no compiler. No operation in it can fail: it uses wrapping and saturating forms,
divisors that are odd, masked indices and masked casts. Half of the seeds also call recursive functions.
"""
import random
import sys

TYPES = {"u8": 8, "u16": 16, "u32": 32, "u64": 64, "i8": 8, "i16": 16, "i32": 32, "i64": 64}
COMPARE = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
           "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}
M64 = (1 << 64) - 1


def signed(t):
    return t[0] == "i"


def wrap(value, t):
    bits = TYPES[t]
    value &= (1 << bits) - 1
    return value - (1 << bits) if signed(t) and value >> (bits - 1) else value


def saturate(value, t):
    bits = TYPES[t] - signed(t)
    return min(max(value, -(1 << bits) if signed(t) else 0), (1 << bits) - 1)


def divide(a, b):
    """Quotient and remainder, rounded toward zero."""
    q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
    return q, a - b * q


def rotate(value, by, t):
    bits = TYPES[t]
    value &= (1 << bits) - 1
    by %= bits
    return wrap(value << by | value >> (bits - by), t)


def mix(h, x):
    h = ((h ^ x) * 0x100000001b3) & M64
    return (h << 23 | h >> 41) & M64


def literal(t, value):
    if signed(t):
        return f"{t}::MIN" if value == -(1 << (TYPES[t] - 1)) else f"({value}{t})"
    return f"{value}{t}"


class Function:
    """One function: its variables, and its statements as (text, what it does to the variables)."""

    def __init__(self, random_, recursions):
        self.r, self.recursions = random_, recursions
        self.vars = {t: [f"{t}_{i}" for i in range(3 if t in ("u64", "u32", "i64") else 2)] for t in TYPES}
        self.loops = 0

    def var(self, t):
        name = self.r.choice(self.vars[t])
        return name, lambda env: env[name]

    def lit(self, t):
        bits = TYPES[t]
        value = wrap(self.r.choice([0, 1, 2, 3, 7, 0x7f, 0x80, 0xff, 0xffff, 1 << (bits - 1), (1 << bits) - 1,
                                    self.r.getrandbits(bits)]), t)
        return literal(t, value), lambda env: value

    def arg(self, t):
        return self.var(t) if self.r.random() < 0.8 else self.lit(t)

    def word(self):
        """A u64 made of some variable."""
        t = self.r.choice(list(TYPES))
        x, f = self.var(t)
        if t == "u64":
            return x, f
        if t == "i64":
            return f"{x}.cast_unsigned()", lambda env: f(env) & M64
        if signed(t):
            return f"i64::from({x}).cast_unsigned()", lambda env: f(env) & M64
        return f"u64::from({x})", f

    def from_word(self, t, text, f):
        bits = TYPES[t]
        masked = f"(({text}) & {hex((1 << bits) - 1)})"
        if bits < 64:
            masked = f"({masked} as u{bits})"
        if signed(t):
            masked += ".cast_signed()"
        return masked, lambda env: wrap(f(env), t)

    def condition(self, depth=0):
        r = self.r
        t = r.choice(list(TYPES))
        kind = r.randrange(5 if depth < 2 else 3)
        if kind < 2:
            (a, fa), (b, fb), op = self.var(t), self.arg(t), r.choice(list(COMPARE))
            return f"{a} {op} {b}", lambda env: COMPARE[op](fa(env), fb(env))
        if kind == 2:
            (a, fa), (b, fb) = self.var(t), self.arg(t)
            return f"({a} & {b}) == 0{t}", lambda env: fa(env) & fb(env) == 0
        if kind == 3:
            c, fc = self.condition(depth + 1)
            return f"!({c})", lambda env: not fc(env)
        (c, fc), (d, fd), op = self.condition(depth + 1), self.condition(depth + 1), r.choice(["&&", "||"])
        both = (lambda env: fc(env) and fd(env)) if op == "&&" else (lambda env: fc(env) or fd(env))
        return f"({c}) {op} ({d})", both

    def expression(self, t):
        r, bits = self.r, TYPES[t]
        (a, fa), (b, fb), (c, fc) = self.var(t), self.arg(t), self.arg(t)
        by, fby = self.var("u32")
        kind = r.randrange(12)
        if kind == 0:
            op = r.choice(["add", "sub", "mul"])
            act = {"add": int.__add__, "sub": int.__sub__, "mul": int.__mul__}[op]
            return f"{a}.wrapping_{op}({b})", lambda env: wrap(act(fa(env), fb(env)), t)
        if kind == 1:
            op = r.choice(["&", "|", "^"])
            act = {"&": int.__and__, "|": int.__or__, "^": int.__xor__}[op]
            return f"{a} {op} {b}", lambda env: wrap(act(fa(env), fb(env)), t)
        if kind == 2:
            op = r.choice(["min", "max"])
            return f"{a}.{op}({b})", lambda env: {"min": min, "max": max}[op](fa(env), fb(env))
        if kind == 3:
            op = r.choice(["add", "sub", "mul"])
            act = {"add": int.__add__, "sub": int.__sub__, "mul": int.__mul__}[op]
            return f"{a}.saturating_{op}({b})", lambda env: saturate(act(fa(env), fb(env)), t)
        if kind == 4:
            op = r.choice(["wrapping_shl", "wrapping_shr", "rotate_left", "rotate_right"])
            act = {"wrapping_shl": lambda x, n: wrap(x << (n % bits), t),
                   "wrapping_shr": lambda x, n: wrap(x >> (n % bits), t),
                   "rotate_left": lambda x, n: rotate(x, n, t),
                   "rotate_right": lambda x, n: rotate(x, -n, t)}[op]
            return f"{a}.{op}({by})", lambda env: act(fa(env), fby(env))
        if kind == 5:
            i = r.randrange(2)
            text = f"{a}.wrapping_{['div', 'rem'][i]}(({b}) | {literal(t, 1)})"
            return text, lambda env: wrap(divide(fa(env), wrap(fb(env) | 1, t))[i], t)
        if kind == 6:
            d, fd = self.condition()
            return f"if {d} {{ {b} }} else {{ {c} }}", lambda env: fb(env) if fd(env) else fc(env)
        if kind == 7:
            op = r.choice(["add", "sub", "mul"])
            act = {"add": int.__add__, "sub": int.__sub__, "mul": int.__mul__}[op]

            def checked(env):
                value = act(fa(env), fb(env))
                return value if wrap(value, t) == value else fc(env)
            return f"match {a}.checked_{op}({b}) {{ Some(v) => v, None => {c} }}", checked
        if kind == 8:
            if r.random() < 0.5:
                return f"!{a}", lambda env: wrap(~fa(env), t)
            return f"{a}.wrapping_neg()", lambda env: wrap(-fa(env), t)
        if kind == 9:
            name = r.choice(["count_ones", "leading_zeros", "trailing_zeros"])
            mask = (1 << bits) - 1
            act = {"count_ones": lambda x: bin(x).count("1"), "leading_zeros": lambda x: bits - x.bit_length(),
                   "trailing_zeros": lambda x: (x & -x).bit_length() - 1 if x else bits}[name]
            return self.from_word(t, f"u64::from({a}.{name}())", lambda env: act(fa(env) & mask))
        if kind == 10:
            return self.from_word(t, *self.word())
        return (f"{a}.wrapping_mul({b}).wrapping_add({c})",
                lambda env: wrap(fa(env) * fb(env) + fc(env), t))

    def statement(self, depth):
        r = self.r
        kind = r.randrange(10 if depth < 2 else 6)
        if kind == 4:
            (i, fi), (x, fx) = self.word(), self.var("u64")
            y, _ = self.var("u64")

            def element(env):
                at = fi(env) & 7
                env["m"][at] = (env["m"][at] + fx(env)) & M64
                env[y] ^= env["m"][env[y] & 7]
            return (f"{{ let i = (({i}) & 7) as usize; m[i] = m[i].wrapping_add({x}); "
                    f"{y} ^= m[({y} & 7) as usize]; }}"), element
        if kind == 5 and self.recursions:
            name, call = r.choice(self.recursions)
            (x, fx), (y, _) = self.word(), self.var("u64")

            def recurse(env):
                env[y] = call(fx(env) & 0x3ff, env[y])
            return f"{y} = {name}(({x}) & 0x3ff, {y});", recurse
        if kind == 6 or kind == 7:
            c, fc = self.condition()
            yes, no = self.block(depth + 1, 3), self.block(depth + 1, 2)

            def branch(env):
                run(yes if fc(env) else no, env)
            return f"if {c} {{ {text(yes)} }} else {{ {text(no)} }}", branch
        if kind >= 8:
            label, i = f"'l{self.loops}", f"i{self.loops}"
            self.loops += 1
            count = r.randrange(1, 9)
            y, _ = self.var("u64")
            first, (c, fc), second = self.block(depth + 1, 2), self.condition(), self.block(depth + 1, 2)
            stop = r.choice(["break", "continue"])

            def loop(env):
                for n in range(count):
                    env[y] ^= n
                    run(first, env)
                    if fc(env):
                        if stop == "break":
                            break
                        continue
                    run(second, env)
            return (f"{label}: for {i} in 0..{count}u64 {{ {y} ^= {i}; {text(first)} if {c} {{ {stop} {label}; }} "
                    f"{text(second)} }}"), loop
        t = r.choice(list(TYPES))
        e, fe = self.expression(t)
        x, _ = self.var(t)

        def assign(env):
            env[x] = fe(env)
        return f"{x} = {e};", assign

    def block(self, depth, count):
        return [self.statement(depth) for _ in range(count)]

    def make(self, name):
        lines, starts = [], []
        for n, (t, x) in enumerate((t, x) for t, names in self.vars.items() for x in names):
            by = (n * 11) % 64
            e, f = self.from_word(t, f"m[{n % 8}].rotate_left({by})",
                                  lambda env, n=n, by=by: rotate(env["m"][n % 8], by, "u64"))
            lines.append(f"    let mut {x}: {t} = {e};")
            starts.append((x, f))
        body = self.block(0, self.r.randrange(5, 12))
        hashed, result = "0", []
        for t, names in self.vars.items():
            for x in names:
                word = x if t == "u64" else f"{x}.cast_unsigned()" if t == "i64" else \
                    f"i64::from({x}).cast_unsigned()" if signed(t) else f"u64::from({x})"
                hashed = f"mix({hashed}, {word})"
                result.append(x)
        for i in range(8):
            hashed = f"mix({hashed}, m[{i}])"
        source = "\n".join([
            f"#[inline(never)]\nfn {name}(a: u64, b: u64, c: u64, d: u64) -> u64 {{",
            "    let mut m = [a, b, c, d, a ^ b, c.wrapping_add(d), !a, b.wrapping_mul(c)];",
            *lines, *("    " + s for s, _ in body), f"    {hashed}", "}"])

        def evaluate(a, b, c, d):
            env = dict(m=[a, b, c, d, a ^ b, (c + d) & M64, a ^ M64, (b * c) & M64])
            for x, f in starts:
                env[x] = f(env)
            run(body, env)
            h = 0
            for x in result:
                h = mix(h, env[x] & M64)
            for i in range(8):
                h = mix(h, env["m"][i])
            return h
        return source, evaluate


def run(statements, env):
    for _, act in statements:
        act(env)


def text(statements):
    return " ".join(s for s, _ in statements)


def recursion(r, name):
    """A recursive function of a depth and a word: in tail position or with work after the call."""
    k, tail = r.getrandbits(32) | 1, r.random() < 0.5
    if tail:
        body = f"{name}(n.wrapping_sub(1), mix(x, n ^ {k}))"
    else:
        body = f"mix({name}(n.wrapping_sub(1), x.wrapping_add({k})), n)"
    source = f"#[partial]\n#[inline(never)]\nfn {name}(n: u64, x: u64) -> u64 {{ if n == 0 {{ x }} else {{ {body} }} }}"

    def call(n, x):
        if tail:
            for at in range(n, 0, -1):
                x = mix(x, at ^ k)
            return x
        x = (x + n * k) & M64
        for at in range(1, n + 1):
            x = mix(x, at)
        return x
    return source, call


INPUTS = [(0, 0, 0, 0), (M64, 1, 1 << 63, 0x7fffffff),
          (0x0123456789abcdef, 0xfedcba9876543210, 3, 0xffffffff00000001), (5, 0x80000000, 0xff, 0xdeadbeefcafef00d)]


def program(seed, functions=40):
    """(source, expected stdout, whether it calls recursive functions)."""
    r = random.Random(seed)
    recursions = [recursion(r, f"r{i}") for i in range(3)] if seed % 2 else []
    calls = [(f"r{i}", call) for i, (_, call) in enumerate(recursions)]
    out = [f"// gen.py {seed} {functions}", "use core::hint::black_box;",
           "#[inline]\nfn mix(h: u64, x: u64) -> u64 { (h ^ x).wrapping_mul(0x100_0000_01b3).rotate_left(23) }",
           *(source for source, _ in recursions)]
    evaluators = []
    for k in range(functions):
        source, evaluate = Function(random.Random(f"{seed}/{k}"), calls).make(f"f{k}")
        out.append(source)
        evaluators.append(evaluate)
    rows = ", ".join("[" + ", ".join(f"{x}" for x in row) + "]" for row in INPUTS)
    out.append(f"const INPUTS: [[u64; 4]; {len(INPUTS)}] = [{rows}];")
    out.append("fn main() {\n    for (j, [a, b, c, d]) in black_box(INPUTS).into_iter().enumerate() {")
    out += [f'        println!("f{k} {{}} {{:x}}", j, f{k}(a, b, c, d));' for k in range(functions)]
    out.append("    }\n}")
    expected = "".join(f"f{k} {j} {f(*row):x}\n" for j, row in enumerate(INPUTS) for k, f in enumerate(evaluators))
    return "\n".join(out) + "\n", expected, bool(recursions)


if __name__ == "__main__":
    words = [w for w in sys.argv[1:] if w != "--expected"]
    made = program(int(words[0]), *map(int, words[1:]))
    print(made["--expected" in sys.argv], end="")
