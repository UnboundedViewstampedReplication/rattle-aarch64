# SPDX-License-Identifier: Apache-2.0
"""Loads and stores at an index, for elements of every size, with the bounds that stop them."""

from part import Base

# A type, how to make an element from the word `w`, and how to fold one, `it`, to a word.
ELEMENTS = {
    "u8": ("u8", "w as u8", "it as u64"),
    "i8": ("i8", "w as i8", "it as u64"),
    "u16": ("u16", "w as u16", "it as u64"),
    "i16": ("i16", "w as i16", "it as u64"),
    "u32": ("u32", "w as u32", "it as u64"),
    "i32": ("i32", "w as i32", "it as u64"),
    "u64": ("u64", "w", "it"),
    "i64": ("i64", "w as i64", "it as u64"),
    "u128": ("u128", "(w as u128) << 64 | !w as u128", "it as u64 ^ ((it >> 64) as u64).wrapping_mul(3)"),
    "f32": ("f32", "(w % 4096) as f32 * 0.5", "it.to_bits() as u64"),
    "f64": ("f64", "(w % 4096) as f64 * 0.5", "it.to_bits()"),
    "bool": ("bool", "w & 8 != 0", "it as u64 + 1"),
    "three": ("[u8; 3]", "[w as u8, 7, (w >> 8) as u8]", "it[0] as u64 ^ (it[2] as u64) << 11 ^ (it[1] as u64) << 30"),
    "six": ("[u16; 3]", "[w as u16, 9, (w >> 16) as u16]", "it[0] as u64 ^ (it[2] as u64) << 21 ^ (it[1] as u64) << 40"),
    "pair": ("(u8, u32)", "(w as u8, (w >> 8) as u32)", "it.0 as u64 ^ (it.1 as u64) << 9"),
    "words": ("(u64, u64)", "(w, !w ^ 5)", "it.0 ^ it.1.rotate_left(9)"),
    "record": ("Record", "Record { key: w, size: w as u16, flags: [w as u8 >> 1; 4], more: (w >> 7) as i32 }",
               "it.key ^ (it.size as u64) << 3 ^ (it.flags[3] as u64) << 17 ^ it.more as u64"),
    "forty": ("[u64; 5]", "[w, 1, w ^ 3, 4, !w]", "it[0] ^ it[2].rotate_left(5) ^ it[4].rotate_left(31) ^ it[3]"),
    "hundred": ("[u8; 100]", "[w as u8; 100]", "it[0] as u64 ^ (it[57] as u64) << 9 ^ (it[99] as u64) << 20"),
    "page": ("[u32; 1025]", "[w as u32; 1025]", "it[0] as u64 ^ (it[511] as u64) << 9 ^ (it[1024] as u64) << 20"),
}
LENGTH = 40
# Around the reach of the immediate offsets, as places in an array of 5000.
PLACES = [1, 2, 31, 32, 63, 64, 255, 256, 257, 511, 512, 1023, 1024, 4095, 4096, 4097, 4999]

FIXED = r"""
#[derive(Clone, Copy)]
struct Record { key: u64, size: u16, flags: [u8; 4], more: i32 }

fn on_places<R: Words>(out: &Out, name: &str, count: usize, f: fn(usize, u64) -> R) {
    if let Some(mut seen) = out.start(name) {
        let mut state = 0x0123_4567_89ab_cdef;
        for at in 0..count {
            f(at, next(&mut state)).show(&mut seen);
        }
        out.end(name, seen);
    }
}

fn numbers(length: usize, seed: u64) -> Vec<u64> {
    let (mut state, mut all) = (seed | 1, Vec::new());
    for _ in 0..length {
        all.push(next(&mut state));
    }
    all
}

#[inline(never)]
fn search(items: &[u64], key: u64) -> usize {
    if items.is_empty() {
        return 0;
    }
    let middle = items.len() / 2;
    if items[middle] < key { middle + 1 + search(&items[middle + 1..], key) } else { search(&items[..middle], key) }
}

#[inline(never)]
fn call_search(at: usize, w: u64) -> usize {
    let mut items = numbers(at, w);
    items.sort();
    let found = search(&items, w);
    if at == 0 { found } else { found * 1000 + search(&items, items[w as usize % at]) }
}

#[inline(never)]
fn visit(edges: &[[u8; 3]], seen: &mut [u8], node: usize, time: u8) -> u8 {
    if seen[node] != 0 {
        return time;
    }
    seen[node] = time;
    let mut now = time + 1;
    for next in edges[node] {
        now = visit(edges, seen, next as usize, now);
    }
    now
}

#[inline(never)]
fn call_visit(at: usize, w: u64) -> (u64, u64) {
    let count = at % 40 + 1;
    let mut edges = Vec::new();
    for word in numbers(count, w) {
        edges.push([(word as usize % count) as u8, ((word >> 20) as usize % count) as u8, ((word >> 40) as usize % count) as u8]);
    }
    let mut seen = vec![0; count];
    let last = visit(&edges, &mut seen, w as usize % count, 1);
    (last as u64, seen.iter().fold(0, |all: u64, &it| all.wrapping_mul(31).wrapping_add(it as u64)))
}

#[inline(never)]
fn fill_paths(grid: &mut [[u32; 9]; 7], row: usize, column: usize) -> u32 {
    if grid[row][column] == 0 {
        let above = if row == 0 { 1 } else { fill_paths(grid, row - 1, column) };
        let before = if column == 0 { 1 } else { fill_paths(grid, row, column - 1) };
        grid[row][column] = above + before;
    }
    grid[row][column]
}

#[inline(never)]
fn call_fill_paths(at: usize, w: u64) -> (u64, u64) {
    let mut grid = [[0; 9]; 7];
    grid[w as usize % 7][at % 9] = 5;
    let last = fill_paths(&mut grid, at % 7, w as usize % 9);
    (last as u64, grid.iter().flatten().fold(0, |all: u64, &it| all.wrapping_mul(31).wrapping_add(it as u64)))
}

#[inline(never)]
fn multiply(a: &[[i64; 6]; 6], b: &[[i64; 6]; 6]) -> [[i64; 6]; 6] {
    let mut product = [[0i64; 6]; 6];
    for i in 0..6 {
        for j in 0..6 {
            for k in 0..6 {
                product[i][j] = product[i][j].wrapping_add(a[i][k].wrapping_mul(b[k][j]));
            }
        }
    }
    product
}

#[inline(never)]
fn call_multiply(at: usize, w: u64) -> u64 {
    let (mut a, mut b) = ([[at as i64; 6]; 6], [[3; 6]; 6]);
    for (n, it) in numbers(36, w).into_iter().enumerate() {
        a[n / 6][n % 6] = it as i64;
        b[n % 6][n / 6] ^= it as i64 >> 9;
    }
    multiply(&a, &b).iter().flatten().fold(0, |all: u64, &it| all.wrapping_mul(31).wrapping_add(it as u64))
}

/// Each index comes from the last load.
#[inline(never)]
fn chase(links: &[u16], start: usize, steps: usize) -> usize {
    let mut at = start;
    for _ in 0..steps {
        at = links[at] as usize;
    }
    at
}

#[inline(never)]
fn call_chase(at: usize, w: u64) -> usize {
    let links: Vec<u16> = numbers(97, w).into_iter().map(|it| (it % 97) as u16).collect();
    chase(&links, at % 97, at * 3)
}

#[inline(never)]
fn histogram(bytes: &[u8], counts: &mut [u32; 256]) {
    for &it in bytes {
        counts[it as usize] += 1;
    }
}

#[inline(never)]
fn call_histogram(at: usize, w: u64) -> u64 {
    let bytes: Vec<u8> = numbers(at * 9, w).into_iter().map(|it| (it >> 58) as u8).collect();
    let mut counts = [0; 256];
    histogram(&bytes, &mut counts);
    counts.iter().fold(0, |all: u64, &it| all.wrapping_mul(31).wrapping_add(it as u64))
}

#[inline(never)]
fn sieve(limit: usize) -> usize {
    let mut is_composite = vec![false; limit + 1];
    let (mut at, mut count) = (2, 0);
    while at <= limit {
        if !is_composite[at] {
            count += 1;
            let mut multiple = at * at;
            while multiple <= limit {
                is_composite[multiple] = true;
                multiple += at;
            }
        }
        at += 1;
    }
    count
}

#[inline(never)]
fn call_sieve(at: usize, w: u64) -> usize {
    sieve(at * 50 + w as usize % 7)
}
"""
CALLS = ["search", "visit", "fill_paths", "multiply", "chase", "histogram", "sieve"]


class Part(Base):
    about = "loads and stores at an index"

    def write(self):
        self.item(FIXED)
        for name in CALLS:
            self.names.append(name)
            self.run(f'on_places(out, "{name}", 60, call_{name});')
        for name in ELEMENTS:
            self.of_element(name)

    def of_element(self, e):
        T, make, fold = ELEMENTS[e]
        word = f"{{ {fold} }}"
        self.item(f"fn make_{e}(w: u64) -> {T} {{\n    {make}\n}}\n\nfn fold_{e}(it: {T}) -> u64 {{\n    {fold}\n}}\n")
        self.item(f"fn list_{e}(length: usize, seed: u64) -> Vec<{T}> {{\n    numbers(length, seed).into_iter().map(make_{e}).collect()\n}}\n")
        self.item(f"#[inline(never)]\nfn all_{e}(items: &[{T}]) -> u64 {{\n    let mut seen = 0u64;\n    for &it in items {{\n        seen = seen.wrapping_mul(31).wrapping_add(fold_{e}(it));\n    }}\n    seen\n}}\n")

        # Reads by a place, then the calls that give each its list.
        reads = {
            "get": ("at: usize", "all[at]", "at"),
            "get_u8": ("at: u8", "all[at as usize]", "at as u8"),
            "get_u16": ("at: u16", "all[at as usize]", "at as u16"),
            "get_u32": ("at: u32", "all[at as usize]", "at as u32"),
            "get_i32": ("at: i32", "all[(at + 3) as usize]", "at as i32 - 3"),
            "get_i64": ("at: i64", "all[-at as usize]", "-(at as i64)"),
            "get_after": ("at: usize", "all[at + 1]", "(at + LENGTH - 1) % LENGTH % (LENGTH - 1)"),
            "get_scaled": ("at: usize", "all[at * 4 + 3]", "at % (LENGTH / 4)"),
            "get_shifted": ("at: usize", "all[at >> 2]", "at * 4 + 1"),
            "get_masked": ("at: usize", "all[at & 31]", "at.wrapping_mul(0x1_0000_0007)"),
            "get_from_end": ("at: usize", "all[all.len() - 1 - at]", "at"),
            "get_wrapped": ("at: u8", "all[at.wrapping_add(250) as usize % LENGTH]", "at as u8"),
        }
        for name, (parameter, place, given) in reads.items():
            full = f"{e}_{name}"
            self.function(full, f"(all: &[{T}], {parameter}) -> u64", f"let it = {place.replace('LENGTH', str(LENGTH))};\n    {fold}")
            self.item(f"#[inline(never)]\nfn call_{full}(at: usize, w: u64) -> u64 {{\n    {full}(&list_{e}({LENGTH}, w), {given.replace('LENGTH', str(LENGTH))})\n}}\n")
            self.run(f'on_places(out, "{full}", {LENGTH}, call_{full});')

        # Changes of a list of `LENGTH` at a place, with the word `w`.
        changes = {
            "set": f"all[at] = make_{e}(w);",
            "set_far": f"all[({LENGTH - 1} - at) ^ 0] = make_{e}(w);\n    all[at] = all[0];",
            "swap": f"all.swap(at, w as usize % {LENGTH});",
            "move_one": f"all[w as usize % {LENGTH}] = all[at];",
            "copy_within": f"all.copy_within(at / 2..at / 2 + 9, w as usize % {LENGTH - 9});",
            "shift_up": f"let last = all.len() - 1;\n    let kept = all[last];\n    for n in (at..last).rev() {{\n        all[n + 1] = all[n];\n    }}\n    all[at] = kept;",
            "fill": f"let it = make_{e}(w);\n    all[at / 2..{LENGTH} - at / 4].fill(it);",
            "by_steps": f"let mut n = at;\n    while n < all.len() {{\n        all[n] = make_{e}(w ^ n as u64);\n        n += at % 7 + 1;\n    }}",
            "reverse": f"all[at / 2..].reverse();",
            "by_parts": f"let (low, high) = all.split_at_mut(at / 2 + 1);\n    low[at / 2] = high[at / 3];\n    high[0] = low[0];",
        }
        for name, body in changes.items():
            full = f"{e}_{name}"
            self.function(full, f"(all: &mut [{T}], at: usize, w: u64)", body)
            self.item(f"#[inline(never)]\nfn call_{full}(at: usize, w: u64) -> u64 {{\n    let mut all = list_{e}({LENGTH}, w ^ 99);\n    {full}(&mut all, at, w);\n    all_{e}(&all)\n}}\n")
            self.run(f'on_places(out, "{full}", {LENGTH}, call_{full});')

        others = {
            "sum": (f"(all: &[{T}], from: usize, to: usize) -> u64",
                    f"let mut seen = 0u64;\n    for &it in &all[from..to] {{\n        seen = seen.wrapping_mul(7) ^ {word};\n    }}\n    seen",
                    f"(&all, at / 2, at / 2 + w as usize % {LENGTH // 2})"),
            "optional": (f"(all: &[{T}], at: usize) -> u64", f"match all.get(at) {{\n        Some(&it) => {word},\n        None => 5,\n    }}", "(&all, at * 2)"),
            "grid": (f"(all: &[{T}], row: usize, column: usize) -> u64",
                     f"let (rows, _) = all.as_chunks::<8>();\n    let it = rows[row][column];\n    {fold}", "(&all, at % 5, w as usize % 8)"),
            "two_steps": (f"(all: &[{T}], places: &[u8], at: usize) -> u64", f"let it = all[places[at] as usize];\n    {fold}",
                          f"(&all, &numbers({LENGTH}, w).into_iter().map(|it| (it % {LENGTH}) as u8).collect::<Vec<u8>>(), at)"),
            "raw": (f"(all: &[{T}], at: usize, back: isize) -> u64",
                    f"let middle = unsafe {{ all.as_ptr().add(at) }};\n    let it = unsafe {{ *middle.offset(-back) }};\n    let one = {word};\n    let it = unsafe {{ *middle.sub(back as usize / 2) }};\n    one.rotate_left(7) ^ {word}",
                    "(&all, at, (w as usize % (at + 1)) as isize)"),
            "unchecked": (f"(all: &[{T}], at: u32) -> u64", f"let it = unsafe {{ *all.get_unchecked(at as usize) }};\n    {fold}", "(&all, at as u32)"),
        }
        for name, (signature, body, given) in others.items():
            full = f"{e}_{name}"
            self.function(full, signature, body)
            self.item(f"#[inline(never)]\nfn call_{full}(at: usize, w: u64) -> u64 {{\n    let all = list_{e}({LENGTH}, w);\n    {full}{given}\n}}\n")
            self.run(f'on_places(out, "{full}", {LENGTH}, call_{full});')

        if e in ("u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "u128"):
            for name, body in (("add_to", "all[at] = all[at].wrapping_add(it);\n    all[at / 2] ^= it;"),
                               ("add_checked", "if let Some(sum) = all[at].checked_add(it) {\n        all[at] = sum;\n    }")):
                full = f"{e}_{name}"
                self.function(full, f"(all: &mut [{T}], at: usize, it: {T})", body)
                self.item(f"#[inline(never)]\nfn call_{full}(at: usize, w: u64) -> u64 {{\n    let mut all = list_{e}({LENGTH}, w ^ 99);\n    {full}(&mut all, at, make_{e}(w));\n    all_{e}(&all)\n}}\n")
                self.run(f'on_places(out, "{full}", {LENGTH}, call_{full});')

        if e != "page":
            # Fixed places, which an instruction may hold, and a place on top of each.
            full = f"{e}_fixed"
            picks = "".join(f"    seen = seen.wrapping_mul(31).wrapping_add({{ let it = all[{at}]; {fold} }});\n    seen ^= {{ let it = all[from + {at - 1}]; {fold} }};\n" for at in PLACES)
            self.function(full, f"(all: &[{T}; 5000], from: usize) -> u64", f"let mut seen = 0u64;\n{picks}    seen")
            self.item(f"#[inline(never)]\nfn call_{full}(at: usize, w: u64) -> u64 {{\n    let all = list_{e}(5000, w);\n    {full}(all.as_array().unwrap(), at)\n}}\n")
            self.run(f'on_places(out, "{full}", 2, call_{full});')
            full = f"{e}_fixed_set"
            stores = "".join(f"    all[{at}] = all[from + {at - 1}];\n" for at in PLACES)
            self.function(full, f"(all: &mut [{T}; 5000], from: usize)", stores.strip())
            self.item(f"#[inline(never)]\nfn call_{full}(at: usize, w: u64) -> u64 {{\n    let mut all = list_{e}(5000, w);\n    {full}(all.as_mut_array().unwrap(), at);\n    all_{e}(&all)\n}}\n")
            self.run(f'on_places(out, "{full}", 2, call_{full});')

        lent = f"&black_box(list_{e}({LENGTH}, 5))"
        for at in (LENGTH, LENGTH + 1, 2**63, 2**64 - 1):
            self.trap(f"{e}_get {at}", f"black_box({e}_get({lent}, black_box({at})));")
            self.trap(f"{e}_set {at}", f"{e}_set(&mut black_box(list_{e}({LENGTH}, 5)), black_box({at}), 1);")
        self.trap(f"{e}_get of none", f"black_box({e}_get(&black_box(list_{e}(0, 5)), black_box(0)));")
        self.trap(f"{e}_get_i32 -4", f"black_box({e}_get_i32({lent}, black_box(-4)));")
        self.trap(f"{e}_get_i64 1", f"black_box({e}_get_i64({lent}, black_box(1)));")
        self.trap(f"{e}_get_u8 200", f"black_box({e}_get_u8({lent}, black_box(200)));")
        self.trap(f"{e}_get_from_end", f"black_box({e}_get_from_end({lent}, black_box({LENGTH})));")
        self.trap(f"{e}_swap", f"{e}_swap(&mut black_box(list_{e}({LENGTH}, 5)), black_box({LENGTH}), 1);")
        self.trap(f"{e}_sum backwards", f"black_box({e}_sum({lent}, black_box(5), black_box(4)));")
        self.trap(f"{e}_sum too far", f"black_box({e}_sum({lent}, black_box(5), black_box({LENGTH + 1})));")
        self.trap(f"{e}_grid column", f"black_box({e}_grid({lent}, black_box(1), black_box(8)));")
        self.trap(f"{e}_grid row", f"black_box({e}_grid({lent}, black_box(5), black_box(0)));")
        self.trap(f"{e}_two_steps", f"black_box({e}_two_steps({lent}, &black_box(vec![{LENGTH}u8]), black_box(0)));")
        if e != "page":
            self.trap(f"{e}_fixed too far", f"black_box({e}_fixed(black_box(list_{e}(5000, 5)).as_array().unwrap(), black_box(2)));")
