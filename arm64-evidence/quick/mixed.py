# SPDX-License-Identifier: Apache-2.0
"""Random functions that mix the classes: arithmetic, shifts, indices, loops, recursion and indirect calls.

They have no operation that can stop the process, so one run covers them all.
"""

import random

from part import BITS, Base, SIGNED, literal, edges

COUNT = 400
SEED = 20261227

FIXED = """
/// Each function gets the same words, a list to change, and a number of calls that it may nest.
type Mixed = fn(u64, u64, u64, &mut [u64; 16], u32) -> u64;

fn on_mixed(out: &Out, name: &str, f: Mixed) {
    if let Some(mut seen) = out.start(name) {
        let mut state = 0x0bad_cafe_0123_4567;
        for round in 0..48 {
            let mut words = [0; 3];
            for it in words.iter_mut() {
                let (word, kind) = (next(&mut state), next(&mut state) >> 60);
                *it = match kind {
                    0 => 0, 1 => u64::MAX, 2 => 1 << 63, 3 => word % 256, 4 => i64::MAX as u64, 5 => word % 256 | !0xff,
                    6 => 1 << (word % 64), 7 => word >> 32, _ => word,
                };
            }
            let mut list = [0; 16];
            for it in list.iter_mut() {
                *it = next(&mut state) >> (round % 50);
            }
            f(words[0], words[1], words[2], &mut list, 3).show(&mut seen);
            for it in list {
                seen.word(it);
            }
        }
        out.end(name, seen);
    }
}
"""


class Writer:
    """One function's body. `scope` maps each variable to its type, and the names in `changing` are `mut`."""

    def __init__(self, chosen, number):
        self.r, self.number, self.fresh = chosen, number, 0
        self.scope, self.changing = {"x": "u64", "y": "u64", "z": "u64"}, []

    def name(self):
        self.fresh += 1
        return f"v{self.fresh}"

    def value(self, t, depth):
        """An expression of the type `t`."""
        r = self.r
        if depth <= 0 or r.random() < 0.12:
            known = [name for name, own in self.scope.items() if own == t]
            if known and r.random() < 0.7:
                return r.choice(known)
            if r.random() < 0.5:
                name, own = r.choice(list(self.scope.items()))
                return f"({name} as {t})"
            if r.random() < 0.4:
                return f"(list[{self.place(0)}] as {t})"
            return literal(t, r.choice(edges(t)))
        bits, a = BITS[t], lambda: self.value(t, depth - 1)
        kind = r.randrange(17)
        if kind < 3:
            return f"{a()}.wrapping_{r.choice(['add', 'sub', 'mul'])}({a()})"
        if kind == 3:
            return f"{a()}.saturating_{r.choice(['add', 'sub', 'mul'])}({a()})"
        if kind == 4:
            return f"{a()}.checked_{r.choice(['add', 'sub', 'mul', 'div', 'rem'])}({a()}).unwrap_or({a()})"
        if kind == 5:
            return f"({a()} {r.choice(['&', '|', '^'])} {a()})"
        if kind == 6:
            return f"({a()} {r.choice(['<<', '>>'])} ({self.value(r.choice(['u8', 'u32', 'u64', 'usize']), depth - 2)} & {bits - 1}))"
        if kind == 7:
            return f"{a()}.{r.choice(['wrapping_shl', 'wrapping_shr', 'unbounded_shl', 'unbounded_shr', 'rotate_left', 'rotate_right'])}({self.value('u32', depth - 2)})"
        if kind == 8:
            return f"{a()}.wrapping_{r.choice(['div', 'rem'])}({a()} | 1)"
        if kind == 9:
            return f"(if {self.test(depth - 1)} {{ {a()} }} else {{ {a()} }})"
        if kind == 10:
            return f"(list[{self.place(depth - 1)}] as {t})"
        if kind in (11, 12):
            other = r.choice(list(BITS))
            return f"({self.value(other, depth - 1)} as {t})"
        if kind == 13:
            return f"{a()}.{r.choice(['min', 'max'])}({a()})"
        if kind == 14:
            return f"({a()}.{r.choice(['count_ones', 'leading_zeros', 'trailing_zeros'])}() as {t})"
        if kind == 15:
            return f"(!{a()})"
        if t in SIGNED:
            return f"{a()}.{r.choice(['wrapping_neg', 'wrapping_abs', 'signum'])}()"
        return f"{a()}.{r.choice(['abs_diff'])}({a()})"

    def place(self, depth):
        r = self.r
        if depth <= 0:
            return str(r.randrange(16))
        t = r.choice(["u8", "u16", "u32", "u64", "usize", "i32", "i64"])
        return r.choice([f"({self.value(t, depth - 1)} & 15) as usize", f"{self.value('usize', depth - 1)} % 16"])

    def test(self, depth):
        r, t = self.r, self.r.choice(list(BITS))
        if r.random() < 0.15:
            return f"{self.value(t, depth)}.overflowing_{r.choice(['add', 'sub', 'mul'])}({self.value(t, depth)}).1"
        # A cast or a literal before `<` needs its parentheses, which `value` writes.
        test = f"{self.value(t, depth)} {r.choice(['<', '<=', '>', '>=', '==', '!='])} {self.value(t, depth)}"
        if r.random() < 0.2:
            return f"({test}) {r.choice(['&&', '||'])} ({self.test(depth - 1)})"
        return test

    def call(self):
        """Of an earlier function, of one from the table, or of this one, while there is fuel."""
        r = self.r
        kinds = ["itself"] + (["direct", "table", "local"] if self.number >= 4 else [])
        kind, words = r.choice(kinds), ", ".join(self.value("u64", 1) for _ in range(3))
        if kind == "itself":
            return f"if fuel > 0 {{ mixed_{self.number}({words}, list, fuel - 1) }} else {{ {self.value('u64', 1)} }}"
        if kind == "direct":
            return f"if fuel > 0 {{ mixed_{r.randrange(self.number)}({words}, list, fuel - 1) }} else {{ {self.value('u64', 1)} }}"
        base = r.randrange(self.number - 3)
        if kind == "table":
            return f"if fuel > 0 {{ let place = {self.place(1)}; TABLE_{self.number // 4 - 1}[place % 4]({words}, list, fuel - 1) }} else {{ {self.value('u64', 1)} }}"
        return f"if fuel > 0 {{ let step: Mixed = if {self.test(1)} {{ mixed_{base} }} else {{ mixed_{base + 2} }}; step({words}, list, fuel - 1) }} else {{ {self.value('u64', 1)} }}"

    def block(self, count, depth, indent):
        """`count` statements. What they declare is out of scope after them."""
        outer, outer_changing = dict(self.scope), list(self.changing)
        lines = [line for _ in range(count) for line in self.statement(depth, indent)]
        self.scope, self.changing = outer, outer_changing
        return lines

    def statement(self, depth, indent):
        r, pad = self.r, "    " * indent
        kind = r.randrange(12)
        if kind < 4 or depth <= 0 and kind > 8:
            t, name = r.choice(list(BITS)), self.name()
            line = f"{pad}let mut {name}: {t} = {self.value(t, 3)};"
            self.scope[name] = t
            self.changing.append(name)
            return [line]
        if kind < 6 and self.changing:
            name = r.choice(self.changing)
            return [f"{pad}{name} = {self.value(self.scope[name], 3)};"]
        if kind < 9:
            sign = r.choice(["=", "^=", "|=", "&="])
            return [f"{pad}let value = {self.value('u64', 2)};", f"{pad}list[{self.place(2)}] {sign} value;"]
        if kind == 9:
            lines = [f"{pad}if {self.test(2)} {{"] + self.block(r.randint(1, 2), depth - 1, indent + 1)
            if r.random() < 0.6:
                lines += [f"{pad}}} else {{"] + self.block(r.randint(1, 2), depth - 1, indent + 1)
            return lines + [f"{pad}}}"]
        if kind == 10:
            name, count = self.name(), r.choice([str(r.randint(1, 20)), f"({self.value('u32', 1)} & 15)"])
            outer = dict(self.scope)
            self.scope[name] = "u32"
            lines = [f"{pad}for {name} in 0u32..{count} {{"] + self.block(r.randint(1, 3), depth - 1, indent + 1) + [f"{pad}}}"]
            self.scope = outer
            return lines
        name = self.name()
        line = f"{pad}let mut {name}: u64 = {self.call()};"
        self.scope[name] = "u64"
        self.changing.append(name)
        return [line]


class Part(Base):
    about = "random mixes of the other classes"

    def write(self):
        self.item(FIXED)
        chosen = random.Random(SEED)
        for number in range(COUNT):
            writer = Writer(chosen, number)
            lines = [line for _ in range(chosen.randint(4, 9)) for line in writer.statement(2, 1)]
            # Every variable counts in the result.
            total = "".join(f".wrapping_mul(31).wrapping_add({name} as u64)" for name in writer.scope)
            self.function(f"mixed_{number}", "(x: u64, y: u64, z: u64, list: &mut [u64; 16], fuel: u32) -> u64",
                          "\n".join(lines).strip() + f"\n    7u64{total}")
            self.run(f'on_mixed(out, "mixed_{number}", mixed_{number});')
            if number % 4 == 3:
                four = ", ".join(f"mixed_{n}" for n in range(number - 3, number + 1))
                self.item(f"static TABLE_{number // 4}: [Mixed; 4] = [{four}];\n")
