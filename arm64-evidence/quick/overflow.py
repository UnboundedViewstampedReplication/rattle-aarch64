# SPDX-License-Identifier: Apache-2.0
"""Integer arithmetic at its limits: wrapped, checked, flagged, clamped, and plain with its panic."""

from part import BITS, Base, SIGNED, UNSIGNED, edges, least, literal, most

INPUTS = """
/// All pairs of edge values, and some others.
fn pairs_of<T: Copy>(edges: &[T], more: usize, make: fn(u64) -> T) -> Vec<(T, T)> {
    let mut all = Vec::new();
    for &a in edges {
        for &b in edges {
            all.push((a, b));
        }
    }
    let mut state = 0x9e37_79b9_7f4a_7c15;
    for _ in 0..more {
        let (a, b, shift) = (next(&mut state), next(&mut state), next(&mut state) % 64);
        all.push((make(a), make(b >> shift)));
    }
    all
}

/// Calls it on the pairs that `can` lets through.
fn on_pairs<T: Copy, R: Words>(out: &Out, name: &str, inputs: &[(T, T)], can: fn(T, T) -> bool, f: fn(T, T) -> R) {
    if let Some(mut seen) = out.start(name) {
        for &(a, b) in inputs {
            if can(a, b) {
                f(a, b).show(&mut seen);
            }
        }
        out.end(name, seen);
    }
}

fn on_each<T: Copy, R: Words>(out: &Out, name: &str, inputs: &[(T, T)], can: fn(T) -> bool, f: fn(T) -> R) {
    if let Some(mut seen) = out.start(name) {
        for &(a, b) in inputs {
            if can(a) {
                f(a).show(&mut seen);
            }
        }
        out.end(name, seen);
    }
}

fn on_lists<T: Copy, R: Words>(out: &Out, name: &str, inputs: &[(T, T)], f: fn(&[(T, T)]) -> R) {
    if let Some(mut seen) = out.start(name) {
        let mut start = 0;
        while start < inputs.len() {
            let end = (start + 1 + start % 9).min(inputs.len());
            f(&inputs[start..end]).show(&mut seen);
            start = end;
        }
        out.end(name, seen);
    }
}
"""


class Part(Base):
    about = "arithmetic that overflows"

    def write(self):
        self.item(INPUTS)
        for t in SIGNED + UNSIGNED:
            self.of_type(t)

    def two(self, t, name, result, body, can="true"):
        full = f"{t}_{name}"
        self.function(full, f"(a: {t}, b: {t}) -> {result}", body)
        self.run(f'on_pairs(out, "{full}", &{t}_pairs(), |a, b| {can}, {full});')

    def one(self, t, name, result, body, can="true"):
        full = f"{t}_{name}"
        self.function(full, f"(a: {t}) -> {result}", body)
        self.run(f'on_each(out, "{full}", &{t}_pairs(), |a| {can}, {full});')

    def stops(self, t, name, *arguments):
        call = ", ".join(f"black_box({literal(t, it)})" for it in arguments)
        self.trap(f"{t}_{name} {' '.join(map(str, arguments))}", f"black_box(black_box({t}_{name} as fn({', '.join([t] * len(arguments))}) -> {t})({call}));")

    def of_type(self, t):
        is_signed, bits, low, high = t in SIGNED, BITS[t], least(t), most(t)
        listed = ", ".join(literal(t, it) for it in edges(t))
        if bits == 8:
            # Every pair.
            self.item(f"fn {t}_pairs() -> Vec<({t}, {t})> {{\n    let mut all = Vec::new();\n    for a in 0..=255u8 {{\n"
                      f"        for b in 0..=255u8 {{\n            all.push((a as {t}, b as {t}));\n        }}\n    }}\n    all\n}}\n")
        else:
            make = f"((it as u128) << 64 | (it as u128).wrapping_mul(0x9e37_79b9_7f4a_7c15)) as {t}" if bits == 128 else f"it as {t}"
            self.item(f"fn {t}_pairs() -> Vec<({t}, {t})> {{\n    pairs_of(&[{listed}], 300, |it| {make})\n}}\n")

        flagged = f"({t}, bool)"
        for op in ("add", "sub", "mul"):
            for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", flagged), ("saturating", t)):
                self.two(t, f"{way}_{op}", result, f"a.{way}_{op}(b)")
        for op in ("div", "rem"):
            for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", flagged)):
                self.two(t, f"{way}_{op}", result, f"a.{way}_{op}(b)", "true" if way == "checked" else "b != 0")
        self.two(t, "saturating_div", t, "a.saturating_div(b)", "b != 0")
        self.two(t, "checked_rem_euclid", f"Option<{t}>", "a.checked_rem_euclid(b)")
        self.two(t, "checked_div_euclid", f"Option<{t}>", "a.checked_div_euclid(b)")
        self.two(t, "abs_diff", "u" + t[1:], "a.abs_diff(b)")
        for op, sign in (("add", "+"), ("sub", "-"), ("mul", "*"), ("div", "/"), ("rem", "%")):
            self.two(t, op, t, f"a {sign} b", f"a.checked_{op}(b).is_some()")
            self.two(t, f"{op}_assign", t, f"let mut it = a;\n    it {sign}= b;\n    it", f"a.checked_{op}(b).is_some()")
        for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", flagged), ("saturating", t)):
            self.two(t, f"{way}_pow", result, f"a.{way}_pow((b & 7) as u32)")

        self.two(t, "add_or_limit", t, f"match a.checked_add(b) {{\n        Some(sum) => sum,\n        None => if a < 1 {{ {t}::MIN }} else {{ {t}::MAX }},\n    }}")
        self.two(t, "branch_on_flag", t, "let (sum, is_over) = a.overflowing_add(b);\n    if is_over { sum ^ 1 } else { sum.wrapping_sub(3) }")
        self.two(t, "sum_goes_back", "bool", "a.wrapping_add(b) < a")
        self.two(t, "difference_goes_up", "bool", "a.wrapping_sub(b) > a")
        self.two(t, "two_checks", f"Option<{t}>", "a.checked_mul(b)?.checked_add(a)?.checked_sub(b)")
        if is_signed:
            self.two(t, "sum_goes_wrong_way", "bool", "let sum = a.wrapping_add(b);\n    (sum < a) != (b < 0)")
            self.two(t, "difference_goes_wrong_way", "bool", "let left = a.wrapping_sub(b);\n    (left > a) != (b < 0)")
            self.two(t, "sum_by_sign_bits", "bool", "let sum = a.wrapping_add(b);\n    ((a ^ sum) & (b ^ sum)) < 0")
            self.two(t, "difference_by_sign_bits", "bool", "let left = a.wrapping_sub(b);\n    ((a ^ b) & (a ^ left)) < 0")
            for op in ("neg", "abs"):
                for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", flagged), ("saturating", t)):
                    self.one(t, f"{way}_{op}", result, f"a.{way}_{op}()")
            self.one(t, "neg", t, "-a", f"a != {t}::MIN")
            self.one(t, "abs", t, "a.abs()", f"a != {t}::MIN")
            self.one(t, "unsigned_abs", "u" + t[1:], "a.unsigned_abs()")
            self.one(t, "signum", t, "a.signum()")
            for op in ("add", "sub"):
                for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", flagged), ("saturating", t)):
                    self.two(t, f"{way}_{op}_unsigned", result, f"a.{way}_{op}_unsigned(b as u{t[1:]})")
        else:
            for op in ("add",):
                for way, result in (("wrapping", t), ("checked", f"Option<{t}>"), ("overflowing", flagged), ("saturating", t)):
                    self.two(t, f"{way}_{op}_signed", result, f"a.{way}_{op}_signed(b as i{t[1:]})")
        if bits < 128:
            # The product of two `u64` can be too large for an `i128`.
            for op, sign in (("add", "+"), ("sub", "-"), ("mul", "*"))[:3 if is_signed or bits < 64 else 2]:
                self.two(t, f"{op}_in_wide", f"Option<{t}>", f"let wide = a as i128 {sign} b as i128;\n    if wide == (wide as {t}) as i128 {{ Some(wide as {t}) }} else {{ None }}")

        constants = [1, 2, 7, 10, 100, high, high - 1]
        if bits > 8:
            constants += [4095, 4096, 32767]
        if bits > 16:
            constants += [65536, 0x12345678]
        if is_signed:
            constants += [-1, -2, -10, low]
        for c in dict.fromkeys(constants):
            it, tag = literal(t, c), str(c).replace("-", "m")
            self.one(t, f"plus_{tag}", f"Option<{t}>", f"a.checked_add({it})")
            self.one(t, f"from_{tag}", f"Option<{t}>", f"{it}.checked_sub(a)")
            self.one(t, f"times_{tag}", f"Option<{t}>", f"a.checked_mul({it})")
            self.one(t, f"over_{tag}", f"Option<{t}>", f"a.checked_div({it})")
            self.one(t, f"left_over_{tag}", t, f"a.wrapping_rem({it})")
            self.one(t, f"plain_plus_{tag}", t, f"a + {it}", f"a.checked_add({it}).is_some()")

        lists = f"(all: &[({t}, {t})]) ->"
        for op in ("add", "mul"):
            full = f"{t}_{op}_until_over"
            self.function(full, f"{lists} ({t}, usize)", f"let (mut total, mut count) = (1 as {t}, 0);\n    for &(a, b) in all {{\n"
                          f"        let Some(next) = total.checked_{op}(a ^ b) else {{ break }};\n        total = next;\n        count += 1;\n    }}\n    (total, count)")
            self.run(f'on_lists(out, "{full}", &{t}_pairs(), {full});')
        full = f"{t}_clamped_total"
        self.function(full, f"{lists} {t}", f"let mut total = 0 as {t};\n    for &(a, b) in all {{\n        total = total.saturating_add(a).saturating_sub(b);\n    }}\n    total")
        self.run(f'on_lists(out, "{full}", &{t}_pairs(), {full});')

        root = 1 << (bits // 2)
        for name in ("add", "add_assign"):
            self.stops(t, name, high, 1)
            self.stops(t, name, high, high)
        self.stops(t, "sub", low, 1)
        self.stops(t, "sub_assign", low, high)
        self.stops(t, "mul", high, 2)
        self.stops(t, "mul", root, root)
        self.stops(t, "mul_assign", high, high)
        self.stops(t, "div", 1, 0)
        self.stops(t, "rem", 1, 0)
        self.stops(t, "div_assign", low, 0)
        self.stops(t, "rem_assign", high, 0)
        self.stops(t, "plain_plus_1", high)
        self.stops(t, f"plain_plus_{high}", 1)
        if is_signed:
            self.stops(t, "add", low, -1)
            self.stops(t, "add", low, low)
            self.stops(t, "sub", 0, low)
            self.stops(t, "sub", high, -1)
            self.stops(t, "mul", low, -1)
            self.stops(t, "mul", -1, low)
            self.stops(t, "mul", low, low)
            self.stops(t, "div", low, -1)
            self.stops(t, "rem", low, -1)
            self.stops(t, "div_assign", low, -1)
            self.stops(t, "neg", low)
            self.stops(t, "abs", low)
            self.stops(t, "plain_plus_m1", low)
