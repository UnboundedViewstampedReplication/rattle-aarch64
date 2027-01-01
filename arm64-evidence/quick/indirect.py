# SPDX-License-Identifier: Apache-2.0
"""Calls through pointers, tables, closures and `dyn`, with many shapes of arguments and results."""

import random

from part import Base

# A type, how to make one from the word `w`, and how to fold one, `it`, to a word.
KINDS = {
    "u8": ("w as u8", "it as u64"),
    "i8": ("w as i8", "it as u64"),
    "u16": ("w as u16", "it as u64"),
    "i32": ("w as i32", "it as u64"),
    "u32": ("w as u32", "it as u64"),
    "u64": ("w", "it"),
    "i64": ("w as i64", "it as u64"),
    "bool": ("w & 4 != 0", "it as u64 + 1"),
    "u128": ("(w as u128) << 64 | !w as u128", "it as u64 ^ (it >> 64) as u64"),
    "f32": ("(w % 1000) as f32 * 0.5", "it.to_bits() as u64"),
    "f64": ("(w % 100_000) as f64 * 0.25", "it.to_bits()"),
    "Two": ("Two { a: w, b: w as u8 }", "it.a ^ it.b as u64"),
    "Small": ("Small { a: w as u8, b: (w >> 9) as u16 }", "it.a as u64 ^ (it.b as u64) << 8"),
    "Many": ("Many { all: [w, !w, w ^ 5, w >> 3, 9] }", "it.all[0] ^ it.all[3].rotate_left(7) ^ it.all[4]"),
    "Big": ("Big { all: [w ^ 1; 9] }", "it.all[0] ^ it.all[8].wrapping_mul(3)"),
    "[u8; 3]": ("[w as u8, 7, (w >> 8) as u8]", "it[0] as u64 ^ (it[2] as u64) << 11"),
    "Option<u32>": ("if w & 1 == 0 { None } else { Some(w as u32) }", "match it { Some(it) => it as u64 ^ 3, None => 99 }"),
    "&'static u64": ("&WORDS[(w % 4) as usize]", "*it"),
    "(f64, u32)": ("((w % 512) as f64, w as u32)", "it.0.to_bits() ^ it.1 as u64"),
}

FIXED = r"""
#[derive(Clone, Copy)]
struct Two { a: u64, b: u8 }

#[derive(Clone, Copy)]
struct Small { a: u8, b: u16 }

#[derive(Clone, Copy)]
struct Many { all: [u64; 5] }

#[derive(Clone, Copy)]
struct Big { all: [u64; 9] }

static WORDS: [u64; 4] = [3, 0xffff_ffff_ffff_fff0, 0x8000_0000, 1 << 40];

fn on_words<R: Words>(out: &Out, name: &str, f: fn(u64, usize) -> R) {
    if let Some(mut seen) = out.start(name) {
        let mut state = 0x1234_5678_9abc_def1;
        for at in 0..60 {
            f(next(&mut state), at).show(&mut seen);
        }
        out.end(name, seen);
    }
}

type Step = fn(u64) -> u64;

fn add_five(w: u64) -> u64 { w.wrapping_add(5) }
fn double(w: u64) -> u64 { w.wrapping_mul(2) }
fn invert(w: u64) -> u64 { !w }
fn turn(w: u64) -> u64 { w.rotate_left(11) }
fn fold_in(w: u64) -> u64 { w ^ (w >> 13) }

static TABLE: [Step; 5] = [add_five, double, invert, turn, fold_in];

struct Machine { step: Step, rest: Option<Step>, all: [Step; 3], count: u64 }

/// A call through a table that the run picks from.
#[inline(never)]
fn from_table(w: u64, at: usize) -> u64 {
    TABLE[at % 5](w) ^ TABLE[(w % 5) as usize](at as u64)
}

/// The last call can be a jump.
#[inline(never)]
fn last_call(w: u64, at: usize) -> u64 {
    TABLE[at % 5](w ^ 9)
}

#[inline(never)]
fn from_struct(w: u64, at: usize) -> u64 {
    let mut machine = Machine { step: TABLE[at % 5], rest: None, all: [double, TABLE[(at + 2) % 5], invert], count: 0 };
    if w & 1 == 0 {
        machine.rest = Some(turn);
    }
    let machine = black_box(machine);
    let mut it = (machine.step)(w).wrapping_add(machine.count);
    if let Some(rest) = machine.rest {
        it = rest(it);
    }
    for step in machine.all {
        it = step(it ^ w);
    }
    it
}

#[inline(never)]
fn runs_code(w: u64, at: usize) -> u64 {
    let code = [w as u8, 3, (w >> 8) as u8, 1, at as u8, 4, 0, (w >> 20) as u8, 2];
    let mut it = w;
    for (place, op) in code.into_iter().enumerate() {
        it = TABLE[op as usize % 5](it).wrapping_add(place as u64);
    }
    it
}

trait Shape {
    fn area(&self) -> u64;
    fn grow(&mut self, by: u64) -> u64;
    fn name(&self) -> u64 { 11 }
    fn both(&self, other: &dyn Shape) -> (u64, u64) { (self.area() ^ self.name(), other.area()) }
}

struct Square { side: u64 }
struct Oblong { width: u32, height: u32, color: u8 }
struct Point;

impl Shape for Square {
    fn area(&self) -> u64 { self.side.wrapping_mul(self.side) }
    fn grow(&mut self, by: u64) -> u64 { self.side = self.side.wrapping_add(by); self.side }
}

impl Shape for Oblong {
    fn area(&self) -> u64 { self.width as u64 * self.height as u64 }
    fn grow(&mut self, by: u64) -> u64 { self.width ^= by as u32; self.color = self.color.wrapping_add(1); self.color as u64 }
    fn name(&self) -> u64 { self.color as u64 }
}

impl Shape for Point {
    fn area(&self) -> u64 { 0 }
    fn grow(&mut self, by: u64) -> u64 { by }
    fn both(&self, other: &dyn Shape) -> (u64, u64) { (other.name(), 1) }
}

#[inline(never)]
fn through_dyn(shape: &mut dyn Shape, by: u64) -> (u64, u64) {
    let before = shape.area();
    let grown = shape.grow(by);
    (before ^ shape.area().rotate_left(1), grown.wrapping_add(shape.name()))
}

#[inline(never)]
fn boxed_shapes(w: u64, at: usize) -> (u64, u64) {
    let mut shapes: Vec<Box<dyn Shape>> = vec![Box::new(Square { side: w >> 40 }), Box::new(Point),
                                                Box::new(Oblong { width: w as u32, height: at as u32, color: 250 })];
    let (a, b) = through_dyn(&mut *shapes[at % 3], w >> 50);
    let (c, d) = shapes[(at + 1) % 3].both(&*shapes[at % 3]);
    (a ^ c, b ^ d)
}

#[inline(never)]
fn calls_closure(f: &dyn Fn(u64, u8) -> u64, w: u64) -> u64 {
    f(w, 3) ^ f(w >> 1, w as u8)
}

#[inline(never)]
fn calls_changing(f: &mut dyn FnMut(u64), count: usize) {
    for n in 0..count {
        f(n as u64 * 3);
    }
}

#[inline(never)]
fn closures(w: u64, at: usize) -> (u64, u64) {
    let (a, b, c) = (w ^ 77, at as u8, [w, 1, 2]);
    let first = calls_closure(&|x, y| x.wrapping_mul(a) ^ (y ^ b) as u64 ^ c[y as usize % 3], w);
    let mut total = b as u64;
    calls_changing(&mut |n| total = total.wrapping_mul(5).wrapping_add(n ^ a), at % 7);
    (first, total)
}

#[inline(never)]
fn maker(w: u64) -> Box<dyn Fn(u64) -> u64> {
    if w % 3 == 0 {
        Box::new(move |it| it ^ w)
    } else if w % 3 == 1 {
        let more = [w, w + 1, 9, 8];
        Box::new(move |it| more[it as usize % 4].wrapping_add(it))
    } else {
        Box::new(fold_in)
    }
}

#[inline(never)]
fn made_closures(w: u64, at: usize) -> u64 {
    let (first, second) = (maker(w >> 1), maker(at as u64));
    first(second(w)) ^ second(at as u64)
}

#[inline(never)]
fn apply<T: Copy, R>(f: fn(T, T) -> R, a: T, b: T) -> R {
    f(a, b)
}

fn smaller<T: PartialOrd>(a: T, b: T) -> T {
    if a < b { a } else { b }
}

#[inline(never)]
fn generic_targets(w: u64, at: usize) -> u64 {
    let a = apply(smaller::<i8>, w as i8, at as i8) as u64;
    let b = apply(smaller::<f64>, w as f64, at as f64 * 1e18).to_bits();
    let c = apply(|x: u128, y| x.wrapping_mul(y), w as u128, w as u128 + 1);
    a ^ b ^ (c >> 70) as u64
}

#[inline(never)]
fn compared(w: u64, at: usize) -> u64 {
    let mut state = w | 1;
    let mut items: Vec<(u32, u8)> = (0..at).map(|_| (next(&mut state) as u32 >> 26, state as u8)).collect();
    let orders: [fn(&(u32, u8), &(u32, u8)) -> std::cmp::Ordering; 3] =
        [|a, b| a.0.cmp(&b.0), |a, b| b.cmp(a), |a, b| (a.1 & 15).cmp(&(b.1 & 15))];
    items.sort_by(orders[at % 3]);
    items.iter().fold(0, |seen: u64, it| seen.wrapping_mul(31).wrapping_add(it.0 as u64 ^ (it.1 as u64) << 32))
}

/// A `match` with many arms can become a jump through a table.
#[inline(never)]
fn dense_match(w: u64, at: usize) -> u64 {
    match at {
@DENSE@
        _ => w,
    }
}

#[inline(never)]
fn sparse_match(w: u64, at: usize) -> u64 {
    match w >> 57 {
        0 => 5, 3 => w ^ 1, 9 => at as u64, 17..=30 => w.wrapping_mul(7), 31 | 33 | 35 => 2, 64 => add_five(w),
        100..=126 => turn(w), 127 => double(at as u64), _ => w >> 9,
    }
}

static HOLES: [Option<Step>; 3] = [Some(add_five), None, Some(turn)];

/// Stops if the table has no function there.
#[inline(never)]
fn from_holes(w: u64, at: usize) -> u64 {
    HOLES[at].unwrap()(w)
}
"""

PLAIN = ["from_table", "last_call", "from_struct", "runs_code", "boxed_shapes", "closures", "made_closures",
         "generic_targets", "compared", "dense_match", "sparse_match"]


class Part(Base):
    about = "indirect calls"

    def write(self):
        dense = "\n".join(f"        {n} => w.wrapping_mul({2 * n + 1}) ^ {n * 37}," if n % 3 else f"        {n} => (w >> {n}).wrapping_add({n}),"
                          for n in range(48))
        self.item(FIXED.replace("@DENSE@", dense))
        for name in PLAIN:
            self.names.append(name)
            self.run(f'on_words(out, "{name}", {name});')
        self.names += ["through_dyn", "calls_closure", "calls_changing", "maker", "from_holes"]
        chosen = random.Random(55)
        for number in range(40):
            count = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 15][number % 12]
            self.shape(number, [chosen.choice(list(KINDS)) for _ in range(count)], list(KINDS)[number % len(KINDS)], chosen)
        self.trap("from_holes 1", "black_box(from_holes(black_box(5), black_box(1)));")
        self.trap("from_holes 3", "black_box(from_holes(black_box(5), black_box(3)));")

    def shape(self, number, kinds, result, chosen):
        """Two targets with one signature, and the ways to call the one that `at` picks."""
        make, fold = KINDS[result]
        parameters = ", ".join(f"p{n}: {kind}" for n, kind in enumerate(kinds))
        for target in "ab":
            order = list(range(len(kinds)))
            chosen.shuffle(order)
            folded = "".join(f"    w = w.wrapping_mul({chosen.choice([3, 31, 0x10001, 0xfffffffb])}).wrapping_add({{ let it = p{n}; {KINDS[kinds[n]][1]} }});\n" for n in order)
            self.function(f"target_{target}{number}", f"({parameters}) -> {result}", f"let mut w = {chosen.randrange(1 << 60)}u64;\n{folded}    {make}")
        types = ", ".join(kinds)
        given = ", ".join("{ let w = w.rotate_left(%d); %s }" % (5 * n, KINDS[kind][0]) for n, kind in enumerate(kinds))
        self.item(f"static PAIR_{number}: [fn({types}) -> {result}; 2] = [target_a{number}, target_b{number}];\n")
        self.function(f"shape_{number}", "(w: u64, at: usize) -> u64",
                      f"let kept = w ^ at as u64;\n    let first = PAIR_{number}[at % 2];\n    let it = first({given});\n    let one = {{ {fold} }};\n"
                      f"    let object: &dyn Fn({types}) -> {result} = if at % 3 == 0 {{ &target_a{number} }} else {{ &target_b{number} }};\n"
                      f"    let it = object({given});\n    let two = {{ {fold} }};\n    one.wrapping_mul(31).wrapping_add(two) ^ kept")
        self.run(f'on_words(out, "shape_{number}", shape_{number});')
