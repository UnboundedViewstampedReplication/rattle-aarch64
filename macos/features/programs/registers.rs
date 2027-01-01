// SPDX-License-Identifier: Apache-2.0

//! More live values than an ARM64 function has registers, kept across calls, loops and swaps, and arguments and
//! results of every shape that a call can pass.

use std::hint::black_box;

#[inline(never)]
fn mix(a: u64, b: u64) -> u64 {
    (a ^ b.rotate_left(17)).wrapping_mul(0x9e37_79b9_7f4a_7c15)
}

/// 40 integers and 40 floats are live across every call.
macro_rules! many {
    ($n:expr, $($place:literal)*) => {{
        let mut whole = [$(mix($n, $place)),*];
        let mut parts = [$(($place as f64 + 0.5) * $n as f64),*];
        for round in 0..black_box(3u64) {
            // The patterns move all of them out of the arrays, into variables of their own.
            whole = kept_whole(whole, round);
            parts = kept_parts(parts, round);
        }
        println!("{:016x}", whole.iter().fold(0, |sum, it| mix(sum, *it)));
        println!("{:016x}", parts.iter().fold(0, |sum, it| mix(sum, it.to_bits())));
    }};
}

macro_rules! kept {
    ($name:ident, $t:ty, $round:ident, $call:expr, $join:expr; $($it:ident)*) => {
        #[inline(never)]
        fn $name(all: [$t; 40], $round: u64) -> [$t; 40] {
            let [$($it),*] = all;
            let join = $join;
            let middle = $call;
            // Each is read again, after the call, in the other order of its use.
            $(let $it = join($it, middle);)*
            let last = $call;
            [$(join(last, $it)),*]
        }
    };
}

kept!(kept_whole, u64, round, mix(round, black_box(5)), |a: u64, b: u64| a.wrapping_add(b ^ a >> 3);
      a0 a1 a2 a3 a4 a5 a6 a7 a8 a9 b0 b1 b2 b3 b4 b5 b6 b7 b8 b9 c0 c1 c2 c3 c4 c5 c6 c7 c8 c9 d0 d1 d2 d3 d4 d5 d6 d7 d8 d9);
kept!(kept_parts, f64, round, half(round as f64, black_box(5.0)), |a: f64, b: f64| a * 0.75 + b;
      a0 a1 a2 a3 a4 a5 a6 a7 a8 a9 b0 b1 b2 b3 b4 b5 b6 b7 b8 b9 c0 c1 c2 c3 c4 c5 c6 c7 c8 c9 d0 d1 d2 d3 d4 d5 d6 d7 d8 d9);

#[inline(never)]
fn half(a: f64, b: f64) -> f64 {
    a * 0.5 + b
}

/// Nineteen arguments of six widths, so that some go on the stack, between floats that have registers of their own.
#[inline(never)]
fn wide_call(a: u8, b: f32, c: u64, d: i16, e: f64, f: u128, g: bool, h: i32, i: f64, j: u64, k: i8, l: f32, m: u16,
             n: i128, o: f64, p: u32, q: (u8, u64), r: f64, s: &str) -> String {
    format!("{a} {b} {c} {d} {e} {f} {g} {h} {i} {j} {k} {l} {m} {n} {o} {p} {q:?} {r} {s}")
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Small(u8, u8, u8);

#[derive(Clone, Copy, Debug, PartialEq)]
struct Mixed {
    byte: u8,
    float: f32,
    whole: u64,
    double: f64,
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Shape {
    Nothing,
    Byte(u8),
    Pair(u32, u32),
    Floats(f64, f64),
    Long([u64; 6]),
}

/// Results in one register, in two, in floating-point registers and in memory.
#[inline(never)]
fn shape(n: u32) -> Shape {
    match n % 5 {
        0 => Shape::Nothing,
        1 => Shape::Byte(n as u8),
        2 => Shape::Pair(n, !n),
        3 => Shape::Floats(n as f64, -1.0 / n as f64),
        _ => Shape::Long([n as u64; 6]),
    }
}

#[inline(never)]
fn small(it: Small, by: u8) -> Small {
    Small(it.2.wrapping_add(by), it.0, it.1)
}

#[inline(never)]
fn mixed(it: Mixed, other: Mixed) -> Mixed {
    Mixed { byte: other.byte, float: it.float + other.float, whole: it.whole ^ other.whole, double: it.double - other.double }
}

/// Eight variables trade places on every round, some of them through a call.
#[inline(never)]
fn traded(n: u64, rounds: u32) -> [u64; 8] {
    let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h) = (n, n + 1, n + 2, n + 3, n + 4, n + 5, n + 6, n + 7);
    for round in 0..rounds {
        (a, b, c, d) = (b, c, d, a);
        (e, f, g, h) = (h, e, mix(f, g), f);
        if round % 3 == 0 {
            (a, h) = (h, a);
        }
    }
    [a, b, c, d, e, f, g, h]
}

/// Integers and floats that turn into each other while both kinds of registers are full.
#[inline(never)]
fn crossed(all: &[f64; 12], n: u64) -> (u64, f64) {
    let [a, b, c, d, e, f, g, h, i, j, k, l] = *all;
    let (mut whole, mut part) = (n, 0.25);
    for round in 0..9u64 {
        let of_whole = (whole % 1000) as f64;
        part = part * 0.5 + of_whole * a + b - c * d + e * f - g + h * i - j + k * l;
        whole = whole.wrapping_add(part.abs() as u64 ^ part.to_bits() >> 50).rotate_left(round as u32);
    }
    (whole, part)
}

#[inline(never)]
fn first_match(list: &[u32], wanted: u32) -> Option<(usize, u32)> {
    let mut before = 0;
    for (place, &it) in list.iter().enumerate() {
        if it % 7 == 0 { continue; }
        if it == wanted { return Some((place, before)); }
        before += it;
    }
    None
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    many!(n as u64, 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39);
    let text = n.to_string();
    println!("{}", wide_call(n as u8, n as f32 / 2.0, !0, -1, n as f64 / 8.0, 1 << 100 | n as u128, n % 2 == 1, -(n as i32), 0.1,
                             1 << 63, -128, -0.0, 65535, i128::MIN + n as i128, 1e300, n, (255, n as u64), -2.5, &text));
    for place in 0..5 {
        println!("{:?}", shape(n + place));
    }
    let (mut turned, mut joined) = (Small(1, 2, n as u8), Mixed { byte: 1, float: 0.5, whole: n as u64, double: 3.0 });
    for round in 0..7 {
        turned = small(turned, round);
        joined = mixed(joined, Mixed { byte: round, float: 1.0, whole: 1 << round, double: n as f64 });
    }
    println!("{turned:?} {joined:?}");
    println!("{:x?}", traded(n as u64, 20 + n % 5));
    let (whole, part) = crossed(&[0.5, n as f64, 2.0, 1.5, 0.25, 8.0, n as f64 / 3.0, 1.0, 4.0, 0.125, 6.0, 0.75], n as u64);
    println!("{whole:x} {:x}", part.to_bits());
    let list: Vec<u32> = (0..60).map(|it| it * 3 + n % 11).collect();
    println!("{:?} {:?}", first_match(&list, n % 11 + 90), first_match(&list, 1000));
}
