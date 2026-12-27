// SPDX-License-Identifier: Apache-2.0

//! `as` between every two numeric types, at the ends of both ranges and near where a float rounds. Integers are cut
//! or extended, and floats go to the nearest value that the integer type has.

use std::hint::black_box;

fn fold(seen: u64, word: u128) -> u64 {
    let step = |seen: u64, word: u64| (seen ^ word).wrapping_mul(0x0000_0100_0000_01b3).rotate_left(29);
    step(step(seen, word as u64), (word >> 64) as u64)
}

/// The value's own bits, so that two zeros differ. A NaN's sign and payload are open.
trait Bits: Copy {
    fn bits(self) -> u128;
}

macro_rules! bits {
    ($($t:ident)*) => {$(impl Bits for $t {
        fn bits(self) -> u128 { self as u128 }
    })*};
}

bits!(u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize);

impl Bits for f32 {
    fn bits(self) -> u128 { if self.is_nan() { 7 } else { self.to_bits() as u128 } }
}

impl Bits for f64 {
    fn bits(self) -> u128 { if self.is_nan() { 7 } else { self.to_bits() as u128 } }
}

macro_rules! to_each {
    ($from:ident, $values:expr, $($to:ident)*) => {
        print!("{}", stringify!($from));
        $({
            #[inline(never)]
            fn cast(it: $from) -> $to { it as $to }

            /// One that starts and ends in memory.
            #[inline(never)]
            fn cast_all(from: &[$from], to: &mut [$to]) {
                for (from, to) in from.iter().zip(to) {
                    *to = *from as $to;
                }
            }

            let values = $values;
            let mut all = [0 as $to; 32];
            cast_all(black_box(&values), &mut all);
            let mut seen = 0;
            for (place, it) in values.iter().enumerate() {
                let alone = cast(black_box(*it));
                assert!(alone.bits() == all[place].bits());
                seen = fold(seen, alone.bits());
            }
            print!(" {}:{seen:016x}", stringify!($to));
        })*
        println!();
    };
}

macro_rules! from_integers {
    ($n:expr, $($from:ident)*) => {$(
        // A bit above and below a power of two, a tie between two floats, and one that isn't quite a tie.
        to_each!($from, {
            let (one, top) = (1 as $from, $from::BITS - 2);
            let high = one << top;
            let after = |places: u32| high >> places.min(top);
            [$from::MIN, $from::MIN + 1, 0, 1, 2, 100, 127, $from::MAX, $from::MAX - 1, $from::MAX / 2, $from::MAX / 3, high,
             high - 1, high + 1, high | after(24), high | after(24) | 1, high | after(23) | after(24), high | after(53),
             high | after(53) | 1, high | after(52) | after(53), !0, !1, !0 << (top / 2), (one << (top / 2)) - 1,
             $n as $from, ($n as $from).wrapping_mul($from::MAX / 7), ($n as $from).wrapping_neg(), !($n as $from)]
        }, u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64);
    )*};
}

macro_rules! from_floats {
    ($n:expr, $($from:ident)*) => {$(
        to_each!($from, [0.0, -0.0, 0.5, -0.5, 0.99999, -0.99999, 1.5, -1.5, 126.9, 127.5, -128.5, -129.0, 255.5, 256.0, 32767.5,
             -32769.0, 65535.5, 65536.0, 2147483647.0, -2147483649.0, 4294967295.0, 9223372036854775807.0, -9223372036854775809.0,
             18446744073709551615.0, 3.4e38, -3.4e38, $from::MAX, $from::INFINITY, $from::NEG_INFINITY, $from::NAN,
             $n as $from * 1000003.7, 16777217.0], u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64);
    )*};
}

/// A narrow value whose register may hold more than its type has.
#[inline(never)]
fn through(a: u64, b: i64) -> (u32, i64, u64, i32, f64, char) {
    let (byte, half) = (a.wrapping_add(200) as u8, b.wrapping_mul(3) as i16);
    let grown = byte.wrapping_add(100);
    (grown as u32, half as i64, half as u64, (grown as i8) as i32, half as f64 / byte as f64, grown as char)
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    from_integers!(n, u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize);
    from_floats!(n, f32 f64);
    println!("{:?} {:?}", through(n as u64, n as i64), through(!0, -(n as i64) - 1));
    println!("{} {}", (n % 2 == 0) as i64 - 3, (char::from_digit(n % 10, 10).unwrap() as u32) as f32);
}
