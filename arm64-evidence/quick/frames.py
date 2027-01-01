# SPDX-License-Identifier: Apache-2.0
"""Recursion: frames of every size, arguments on the stack, values that live across calls, and overflow."""

from part import Base

# Around the reach of each form of a load, a store and an addition to `sp`, in bytes.
SIZES = [8, 16, 24, 64, 240, 248, 256, 264, 496, 504, 512, 520, 1008, 1024, 2048, 4064, 4072, 4080, 4088, 4096, 4104, 4112,
         8192, 16376, 16384, 32744, 32752, 32760, 32768, 32776, 65536, 131072, 262144, 1048576]
# The first of these is the largest frame that Quick takes, about.
HUGE = [2 << 20, (2 << 20) + 65536]
COUNTS = [0, 1, 4, 5, 6, 7, 8, 9, 10, 13, 16, 24]

FIXED = r"""
fn on_numbers<R: Words>(out: &Out, name: &str, inputs: &[u64], f: fn(u64) -> R) {
    if let Some(mut seen) = out.start(name) {
        for &it in inputs {
            f(it).show(&mut seen);
        }
        out.end(name, seen);
    }
}

#[inline(never)]
fn fib(n: u64) -> u64 {
    if n < 2 { n } else { fib(n - 1) + fib(n - 2) }
}

#[inline(never)]
fn ackermann(m: u64, n: u64) -> u64 {
    if m == 0 {
        n + 1
    } else if n == 0 {
        ackermann(m - 1, 1)
    } else {
        ackermann(m - 1, ackermann(m, n - 1))
    }
}

#[inline(never)]
fn takeuchi(x: i32, y: i32, z: i32) -> i32 {
    if y >= x { z } else { takeuchi(takeuchi(x - 1, y, z), takeuchi(y - 1, z, x), takeuchi(z - 1, x, y)) }
}

#[inline(never)]
fn is_even(n: u64) -> bool {
    if n == 0 { true } else { is_odd(n - 1) }
}

#[inline(never)]
fn is_odd(n: u64) -> bool {
    if n == 0 { false } else { is_even(n - 1) }
}

/// Not a tail call, so 20,000 frames are open at once.
#[inline(never)]
fn deep(n: u64) -> u64 {
    if n == 0 { 1 } else { deep(n - 1).wrapping_mul(3).wrapping_add(n) }
}

#[inline(never)]
fn greatest_divisor(a: u64, b: u64) -> u64 {
    if b == 0 { a } else { greatest_divisor(b, a % b) }
}

#[inline(never)]
fn hanoi(n: u8, from: usize, to: usize, by: usize, pegs: &mut [u64; 3]) -> u64 {
    if n == 0 {
        return 0;
    }
    let before = hanoi(n - 1, from, by, to, pegs);
    pegs[from] -= n as u64;
    pegs[to] += n as u64;
    before + 1 + hanoi(n - 1, by, to, from, pegs)
}

#[inline(never)]
fn queens(size: u32, columns: u32, left: u32, right: u32) -> u32 {
    let all = (1 << size) - 1;
    if columns == all {
        return 1;
    }
    let (mut free, mut count) = (all & !(columns | left | right), 0);
    while free != 0 {
        let place = free & free.wrapping_neg();
        free ^= place;
        count += queens(size, columns | place, (left | place) << 1, (right | place) >> 1);
    }
    count
}

#[inline(never)]
fn arrange(items: &mut [u8], at: usize, seen: &mut u64) {
    if at == items.len() {
        for &it in items.iter() {
            *seen = seen.wrapping_mul(31).wrapping_add(it as u64);
        }
        return;
    }
    for other in at..items.len() {
        items.swap(at, other);
        arrange(items, at + 1, seen);
        items.swap(at, other);
    }
}

#[inline(never)]
fn quick_sort(items: &mut [i64]) {
    if items.len() < 2 {
        return;
    }
    let (last, mut low) = (items.len() - 1, 0);
    items.swap(last / 2, last);
    for at in 0..last {
        if items[at] < items[last] {
            items.swap(at, low);
            low += 1;
        }
    }
    items.swap(low, last);
    let (below, above) = items.split_at_mut(low);
    quick_sort(below);
    quick_sort(&mut above[1..]);
}

#[inline(never)]
fn merge_sort(items: &[i64]) -> Vec<i64> {
    if items.len() < 2 {
        return items.to_vec();
    }
    let (left, right) = (merge_sort(&items[..items.len() / 2]), merge_sort(&items[items.len() / 2..]));
    let (mut all, mut i, mut j) = (Vec::new(), 0, 0);
    while i < left.len() || j < right.len() {
        if j == right.len() || i < left.len() && left[i] <= right[j] {
            all.push(left[i]);
            i += 1;
        } else {
            all.push(right[j]);
            j += 1;
        }
    }
    all
}

struct Node {
    key: u64,
    left: Option<Box<Node>>,
    right: Option<Box<Node>>,
}

#[inline(never)]
fn insert(place: &mut Option<Box<Node>>, key: u64) -> bool {
    match place {
        None => {
            *place = Some(Box::new(Node { key, left: None, right: None }));
            true
        }
        Some(node) => {
            if key == node.key {
                false
            } else if key < node.key {
                insert(&mut node.left, key)
            } else {
                insert(&mut node.right, key)
            }
        }
    }
}

#[inline(never)]
fn measure(place: &Option<Box<Node>>, depth: u64) -> (u64, u64) {
    match place {
        None => (depth, 0),
        Some(node) => {
            let (left, a) = measure(&node.left, depth + 1);
            let (right, b) = measure(&node.right, depth + 1);
            (left.max(right), a.wrapping_mul(31).wrapping_add(node.key).wrapping_mul(17).wrapping_add(b))
        }
    }
}

/// Floats and 128-bit numbers have to survive the calls too.
#[inline(never)]
fn with_floats(n: u64, a: f64, b: f32, c: f64) -> f64 {
    if n == 0 {
        return a - b as f64 * c;
    }
    let (x, y) = (a * 1.5 + c, b * 0.25 - 1.0);
    let first = with_floats(n - 1, x, y, a);
    let second = with_floats(n / 2, c, y + 2.0, x);
    first * 0.5 + x - y as f64 + second * a
}

#[inline(never)]
fn with_long(n: u64, a: u128, b: i128) -> u128 {
    if n == 0 {
        return a ^ b as u128;
    }
    let (x, y) = (a.wrapping_mul(0x1_0000_0001_0000_0001_0000_0001), b.wrapping_sub(n as i128) >> 3);
    let first = with_long(n - 1, x, y);
    with_long(n / 2, first.rotate_left(17), y.wrapping_neg()).wrapping_add(x) ^ (y as u128) ^ first
}

#[inline(never)]
fn by_pointer(n: u64, step: fn(u64, u64) -> u64, seed: u64) -> u64 {
    if n == 0 { seed } else { step(by_pointer(n - 1, step, seed ^ n), n) }
}

#[inline(never)]
fn by_closure(n: u64, step: &dyn Fn(u64) -> u64) -> u64 {
    if n == 0 { step(1) } else { by_closure(n - 1, &|it| step(it.wrapping_mul(n) ^ 5)) }
}

/// The recursion goes through the table and back.
static STEPS: [fn(u64, u64) -> u64; 3] = [halve, triple, stay];

#[inline(never)]
fn halve(n: u64, seen: u64) -> u64 {
    if n < 2 { seen } else { STEPS[(n % 3) as usize](n / 2, seen.wrapping_mul(7).wrapping_add(n)) }
}

#[inline(never)]
fn triple(n: u64, seen: u64) -> u64 {
    if n < 2 { seen } else { STEPS[(n % 2 + 1) as usize](n / 3, seen ^ n) + 1 }
}

#[inline(never)]
fn stay(n: u64, seen: u64) -> u64 {
    if n < 2 { seen } else { STEPS[(n % 5 % 3) as usize](n - 1, seen.rotate_left(9)) ^ n }
}

#[inline(never)]
fn sorted(length: u64) -> u64 {
    let (mut state, mut items) = (length + 1, Vec::new());
    for _ in 0..length {
        items.push(next(&mut state) as i64 >> (length % 60));
    }
    let merged = merge_sort(&items);
    quick_sort(&mut items);
    let mut seen = (merged == items) as u64;
    for it in items {
        seen = seen.wrapping_mul(31).wrapping_add(it as u64);
    }
    seen
}

#[inline(never)]
fn arranged(length: u64) -> u64 {
    let (mut items, mut seen) = ([1, 2, 3, 4, 5, 6, 7], 0);
    arrange(&mut items[..length as usize % 8], 0, &mut seen);
    seen
}

#[inline(never)]
fn moved(height: u64) -> u64 {
    let mut pegs = [height * (height + 1) / 2, 0, 0];
    let moves = hanoi(height as u8, 0, 2, 1, &mut pegs);
    moves * 1_000_000 + pegs[0] * 10_000 + pegs[1] * 100 + pegs[2]
}

#[inline(never)]
fn planted(count: u64) -> (u64, u64) {
    let (mut root, mut state, mut fresh) = (None, 77, 0);
    for _ in 0..count {
        fresh += insert(&mut root, next(&mut state) % 500) as u64;
    }
    let (depth, seen) = measure(&root, 0);
    (depth * 1000 + fresh, seen)
}

/// These two never end, so the stack does.
#[inline(never)]
fn endless(n: u64) -> u64 {
    endless(black_box(n) + 1) ^ n
}

#[inline(never)]
fn endless_with_room(n: u64) -> u64 {
    let mut room = [n; 3000];
    black_box(&mut room);
    endless_with_room(room[n as usize % 3000] + 1) ^ room[(n as usize + 7) % 3000]
}
"""

# Each with a call for the number `n`, and the numbers.
CALLS = [("fib", "u64", "fib(n)", "0..24"), ("ackermann", "u64", "ackermann(n / 6, n % 6)", "0..18"),
         ("takeuchi", "i32", "takeuchi(n as i32, (n / 2) as i32, (n / 7) as i32)", "0..16"),
         ("is_even", "bool", "is_even(n)", "0..50"), ("is_odd", "bool", "is_odd(n * 97)", "0..50"),
         ("deep", "u64", "deep(n * 1000)", "0..21"), ("hanoi", "u64", "moved(n)", "0..13"),
         ("greatest_divisor", "u64", "greatest_divisor(n * 360_360, 1_000_000_007 % (n * 77 + 1) * 24)", "0..200"),
         ("queens", "u32", "queens(n as u32, 0, 0, 0)", "1..9"), ("arrange", "u64", "arranged(n)", "0..8"),
         ("quick_sort", "u64", "sorted(n * n)", "0..30"), ("insert", "(u64, u64)", "planted(n * 40)", "0..12"),
         ("with_floats", "f64", "with_floats(n, 1.25, 0.5, -3.0)", "0..14"),
         ("with_long", "u128", "with_long(n, 0x1234_5678_9abc_def0_1122_3344_5566_7788, -987_654_321_012_345_678_901_234_567)", "0..16"),
         ("by_pointer", "u64", "by_pointer(n, |a, b| a.wrapping_mul(b) ^ (a >> 7), 9)", "0..40"),
         ("by_closure", "u64", "by_closure(n, &|it| it.rotate_left(n as u32) ^ n)", "0..40"),
         ("halve", "u64", "halve(n * 1_234_567, n)", "0..60")]


class Part(Base):
    about = "recursion and frames"

    def write(self):
        self.item(FIXED)
        for name, result, call, numbers in CALLS:
            self.names.append(name)
            self.item(f"#[inline(never)]\nfn call_{name}(n: u64) -> {result} {{\n    {call}\n}}\n")
            self.run(f'on_numbers(out, "{name}", &({numbers}).collect::<Vec<u64>>(), call_{name});')
        for name in ("ackermann", "takeuchi", "is_odd", "arrange", "merge_sort", "measure", "triple", "stay"):
            if name not in self.names:
                self.names.append(name)
        for size in SIZES:
            self.sized(size, min(40, 3_000_000 // size))
        for size in HUGE:
            self.sized(size, 0)
        for count in COUNTS:
            self.arguments(count)
        for count in (1, 2, 3, 5, 6, 7, 8, 9, 20):
            self.results(count)
        self.mixed_arguments()
        self.aligned()
        self.trap("endless", "black_box(endless(black_box(0)));")
        self.trap("endless_with_room", "black_box(endless_with_room(black_box(0)));")
        self.names += ["endless", "endless_with_room"]

    def sized(self, size, depth):
        """Each level fills an array, lends it to the next, and then finds it unchanged but for one word."""
        words, name = size // 8, f"frame_of_{size}"
        self.function(name, "(n: u64, above: &mut [u64]) -> u64",
                      f"let (a, b, c) = (n.wrapping_mul(0x9e37), n ^ 0x55, black_box(n) + 3);\n"
                      f"    let mut room = [0u64; {words}];\n    let step = {max(1, words // 97)};\n    let mut at = 0;\n"
                      f"    while at < {words} {{\n        room[at] = a.wrapping_add(at as u64);\n        at += step;\n    }}\n"
                      f"    room[{words - 1}] = b;\n    black_box(&mut room);\n"
                      f"    let below = if n == 0 {{ 1 }} else {{ {name}(n - 1, &mut room) }};\n"
                      f"    let place = (n as usize * 13) % above.len();\n    above[place] = above[place].wrapping_add(below ^ c);\n"
                      f"    let mut sum = below;\n    at = 0;\n    while at < {words} {{\n        sum = sum.wrapping_mul(31).wrapping_add(room[at]);\n        at += step;\n    }}\n"
                      f"    sum ^ room[{words - 1}] ^ a.rotate_left(3) ^ b.wrapping_mul(c)")
        self.item(f"#[inline(never)]\nfn from_{size}(n: u64) -> u64 {{\n    let mut above = [n; 5];\n    let it = {name}(n, &mut above);\n    it ^ above[0] ^ above[3].rotate_left(5)\n}}\n")
        self.run(f'on_numbers(out, "{name}", &(0..={depth}).collect::<Vec<u64>>(), from_{size});')

    def arguments(self, count):
        """The arguments change places at each level, in a tail call and in a call that isn't one."""
        names = [f"a{n}" for n in range(count)]
        declared = "".join(f", {it}: u64" for it in names)
        turned = "".join(f", {it}" for it in names[1:] + names[:1])
        flipped = "".join(f", {it}" for it in reversed(names))
        mixed = "".join(f".wrapping_mul(31).wrapping_add({it})" for it in names)
        self.function(f"turn_{count}", f"(n: u64{declared}) -> u64",
                      f"if n == 0 {{\n        return 7u64{mixed};\n    }}\n    turn_{count}(n - 1{turned})")
        self.function(f"flip_{count}", f"(n: u64{declared}) -> u64",
                      f"if n == 0 {{\n        return 9u64{mixed};\n    }}\n    let below = flip_{count}(n - 1{flipped});\n    let other = turn_{count}(n % 3{turned});\n    (below ^ other){mixed}")
        start = "".join(f", n.wrapping_mul({2 * k + 3}).rotate_left({k})" for k in range(count))
        for kind in ("turn", "flip"):
            self.item(f"#[inline(never)]\nfn start_{kind}_{count}(n: u64) -> u64 {{\n    {kind}_{count}(n{start})\n}}\n")
            self.run(f'on_numbers(out, "{kind}_{count}", &(0..40).collect::<Vec<u64>>(), start_{kind}_{count});')

    def results(self, count):
        """A struct of so many words comes back through each level."""
        self.item(f"#[derive(Clone, Copy)]\nstruct Of{count} {{\n    it: [u64; {count}],\n}}\n")
        self.function(f"give_{count}", f"(n: u64, last: Of{count}) -> Of{count}",
                      f"if n == 0 {{\n        return last;\n    }}\n    let mut changed = last;\n    changed.it[n as usize % {count}] ^= n;\n"
                      f"    let mut back = give_{count}(n - 1, changed);\n    back.it[(n as usize + 1) % {count}] = back.it[(n as usize + 1) % {count}].wrapping_mul(5).wrapping_add(last.it[{count - 1}]);\n    back")
        self.item(f"#[inline(never)]\nfn start_give_{count}(n: u64) -> u64 {{\n    let mut seen = 0u64;\n    for it in give_{count}(n, Of{count} {{ it: [n * 3 + 1; {count}] }}).it {{\n        seen = seen.wrapping_mul(31).wrapping_add(it);\n    }}\n    seen\n}}\n")
        self.run(f'on_numbers(out, "give_{count}", &(0..40).collect::<Vec<u64>>(), start_give_{count});')

    def mixed_arguments(self):
        declared = "a: u8, b: i16, c: f64, d: u128, e: (u32, u32), f: bool, g: f32, h: i64, i: &[u16], j: i8, k: f64, l: u32, m: i128, o: [u8; 5]"
        self.function("many_kinds", f"(n: u64, {declared}) -> u64",
                      "if n == 0 {\n        let mut seen = a as u64 ^ b as u64 ^ c.to_bits() ^ d as u64 ^ (d >> 64) as u64 ^ e.0 as u64;\n"
                      "        seen = seen.wrapping_mul(31).wrapping_add(e.1 as u64 ^ f as u64 ^ g.to_bits() as u64 ^ h as u64);\n"
                      "        seen = seen.wrapping_mul(31).wrapping_add(i[0] as u64 ^ i.len() as u64 ^ j as u64 ^ k.to_bits() ^ l as u64);\n"
                      "        return seen.wrapping_mul(31).wrapping_add(m as u64 ^ (m >> 64) as u64 ^ o[0] as u64 ^ (o[4] as u64) << 9);\n    }\n"
                      "    let rest = if i.len() > 1 { &i[1..] } else { i };\n"
                      "    let below = many_kinds(n - 1, a.wrapping_add(200), b.wrapping_mul(-3), k * 0.5, d.rotate_left(9), (e.1, l), !f, g + 1.0, h ^ b as i64, rest, j.wrapping_sub(100), c + 0.25, e.0 ^ a as u32, m.wrapping_mul(-7), [o[4], o[0], o[1], o[2], a]);\n"
                      "    below ^ a as u64 ^ (b as u64) << 8 ^ c.to_bits() ^ (d >> 60) as u64 ^ m as u64 ^ (j as u64).rotate_left(3) ^ o[2] as u64")
        self.item("#[inline(never)]\nfn start_many_kinds(n: u64) -> u64 {\n    let words = [n as u16, 5, 6, 7];\n"
                  "    many_kinds(n, n as u8, (n as i16).wrapping_mul(-999), 0.75, (n as u128) << 70 | 5, (n as u32, !0), n % 2 == 0, 1.5, -5, &words, -7, n as f64, 0x8000_0000, -(n as i128) << 80, [1, 2, 3, 4, n as u8])\n}\n")
        self.run('on_numbers(out, "many_kinds", &(0..40).collect::<Vec<u64>>(), start_many_kinds);')

    def aligned(self):
        for align in (16, 32, 64):
            self.item(f"#[repr(align({align}))]\nstruct To{align} {{\n    it: [u8; {align}],\n}}\n")
            self.function(f"aligned_{align}", "(n: u64) -> u64",
                          f"let mut room = To{align} {{ it: [n as u8; {align}] }};\n    let small = black_box(n as u8);\n    let lent = black_box(&mut room);\n    lent.it[n as usize % {align}] ^= small;\n"
                          f"    let rest = (lent as *mut To{align} as usize % {align}) as u64;\n    let below = if n == 0 {{ 3 }} else {{ aligned_{align}(n - 1) }};\n"
                          f"    below.wrapping_mul(31) ^ rest * 1000 + room.it[(n as usize + 1) % {align}] as u64 + room.it[n as usize % {align}] as u64")
            self.run(f'on_numbers(out, "aligned_{align}", &(0..12).collect::<Vec<u64>>(), aligned_{align});')
