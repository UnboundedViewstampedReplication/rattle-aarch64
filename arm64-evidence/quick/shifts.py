# SPDX-License-Identifier: Apache-2.0
"""Shifts and rotations by an amount that only the run knows."""

from part import BITS, Base, SIGNED, edges, literal, most

INPUTS = """
/// Every amount up to 260, and some that are far too large.
fn amounts() -> Vec<u32> {
    let mut all = Vec::new();
    for amount in 0..=260 {
        all.push(amount);
    }
    for amount in [511, 512, 65_535, 65_536, 65_537, 0x7fff_ffff, 0x8000_0000, 0x8000_0001, 0xffff_ff01, 0xffff_ffff] {
        all.push(amount);
    }
    all
}

fn on_amounts<T: Copy, R: Words>(out: &Out, name: &str, values: &[T], can: fn(u32) -> bool, f: fn(T, u32) -> R) {
    if let Some(mut seen) = out.start(name) {
        for amount in amounts() {
            if can(amount) {
                for &value in values {
                    f(value, amount).show(&mut seen);
                }
            }
        }
        out.end(name, seen);
    }
}

fn on_two<T: Copy, R: Words>(out: &Out, name: &str, values: &[T], can: fn(u32) -> bool, f: fn(T, T, u32) -> R) {
    if let Some(mut seen) = out.start(name) {
        for amount in amounts() {
            if can(amount) {
                let mut other = values.len();
                for &value in values {
                    other -= 1;
                    f(value, values[other], amount).show(&mut seen);
                }
            }
        }
        out.end(name, seen);
    }
}
"""


class Part(Base):
    about = "shifts by variable amounts"

    def write(self):
        self.item(INPUTS)
        for t in BITS:
            self.of_type(t)

    def by(self, t, name, result, body, can="true"):
        full = f"{t}_{name}"
        self.function(full, f"(a: {t}, n: u32) -> {result}", body)
        self.run(f'on_amounts(out, "{full}", &{t}_values(), |n| {can}, {full});')

    def with_two(self, t, name, result, body, can="true"):
        full = f"{t}_{name}"
        self.function(full, f"(a: {t}, b: {t}, n: u32) -> {result}", body)
        self.run(f'on_two(out, "{full}", &{t}_values(), |n| {can}, {full});')

    def of_type(self, t):
        bits = BITS[t]
        # A spread of bits shows more than the edges do.
        values = edges(t)[::2] + [most(t) // 255 * 0x5A % (most(t) + 1), most(t) // 7 * 3]
        self.item(f"fn {t}_values() -> Vec<{t}> {{\n    vec![{', '.join(literal(t, it) for it in values)}]\n}}\n")
        for side, sign in (("shl", "<<"), ("shr", ">>")):
            for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", f"({t}, bool)"), ("unbounded", t)):
                self.by(t, f"{way}_{side}", result, f"a.{way}_{side}(n)")
            self.by(t, side, t, f"a {sign} n", f"n < {bits}")
            self.by(t, f"{side}_assign", t, f"let mut it = a;\n    it {sign}= n;\n    it", f"n < {bits}")
            for count in BITS:
                if BITS[count] != 32 or count == "i32":
                    self.by(t, f"{side}_by_{count}", t, f"a {sign} (n as {count})", f"n < {min(bits, most(count) + 1)}")
            self.by(t, f"{side}_masked", t, f"a {sign} (n & {bits - 1})")
            self.by(t, f"{side}_back", t, f"a {sign} ({bits - 1} - n)", f"n < {bits}")
            self.by(t, f"{side}_one", t, f"(1 as {t}) {sign} n", f"n < {bits}")
            self.by(t, f"{side}_limits", t, f"({t}::MIN {sign} n) ^ ({t}::MAX {sign} n)", f"n < {bits}")
            self.by(t, f"{side}_twice", t, f"(a {sign} (n / 2)) {sign} (n - n / 2)", f"n < {bits}")
            self.by(t, f"{side}_or_zero", t, f"if n < {bits} {{ a {sign} n }} else {{ 0 }}")
            for fixed in (0, 1, bits // 2 - 1, bits // 2, bits - 1):
                self.by(t, f"{side}_{fixed}", t, f"(a ^ n as {t}) {sign} {fixed}")
        self.by(t, "there_and_back", t, "(a << n) >> n", f"n < {bits}")
        self.by(t, "back_and_there", t, "(a >> n) << n", f"n < {bits}")
        self.by(t, "bit", "bool", "(a >> n) & 1 != 0", f"n < {bits}")
        self.by(t, "set_bit", t, f"a | (1 as {t}) << n", f"n < {bits}")
        self.by(t, "clear_bit", t, f"a & !((1 as {t}) << n)", f"n < {bits}")
        self.by(t, "low_bits", t, f"a & ((1 as {t}) << n).wrapping_sub(1)", f"n < {bits}")
        self.by(t, "rotate_left", t, "a.rotate_left(n)")
        self.by(t, "rotate_right", t, "a.rotate_right(n)")
        self.by(t, "sum_then_shift", t, "a.wrapping_add(a).wrapping_add(3) >> n", f"n < {bits}")
        self.by(t, "shift_then_compare", "bool", f"(a << n) < ({t}::MAX >> n)", f"n < {bits}")
        self.by(t, "steps_to_zero", "u32", f"let (mut it, mut steps) = (a, 0);\n    while it != 0 && it != (0 as {t}).wrapping_sub(1) {{\n        it >>= n % {bits - 1} + 1;\n        steps += 1;\n    }}\n    steps")
        self.with_two(t, "funnel", t, f"(a << n) | (b >> ({bits} - n))", f"n > 0 && n < {bits}")
        self.with_two(t, "turn", t, f"(a << n) | (a >> ({bits} - n)) ^ b", f"n > 0 && n < {bits}")
        self.with_two(t, "shift_by_other", t, f"a.wrapping_shl(b as u32).wrapping_shr(n)")
        self.with_two(t, "choose_side", t, f"if a < b {{ a << (n % {bits}) }} else {{ b >> (n % {bits}) }}")

        for side in ("shl", "shr"):
            for amount in (bits, bits + 1, 256, 2**32 - 1):
                self.stop(t, side, "u32", amount)
            self.stop(t, f"{side}_assign", "u32", bits)
        for side, sign in (("shl", "<<"), ("shr", ">>")):
            for count in ("i8", "i32", "i64", "i128", "u8", "u64", "u128"):
                name = f"{t}_{side}_raw_{count}"
                self.item(f"#[inline(never)]\nfn {name}(a: {t}, n: {count}) -> {t} {{\n    a {sign} n\n}}\n")
                wrong = [-1, -bits] if count in SIGNED else [bits, most(count)]
                if BITS[count] >= 64:
                    # The low half alone would be in range.
                    wrong.append(2**32 if BITS[count] == 64 else 2**64)
                for amount in wrong:
                    self.trap(f"{name} {amount}", f"black_box(black_box({name} as fn({t}, {count}) -> {t})(black_box(1), black_box({literal(count, amount)})));")

    def stop(self, t, name, count, amount):
        self.trap(f"{t}_{name} by {amount}", f"black_box(black_box({t}_{name} as fn({t}, {count}) -> {t})(black_box(1), black_box({amount})));")
