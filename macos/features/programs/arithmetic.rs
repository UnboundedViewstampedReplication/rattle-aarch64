// SPDX-License-Identifier: Apache-2.0

//! Arithmetic at the ends of each type's range. Every line has one operation at one type, on all pairs of the values
//! that are listed, each with one that the command line's number gives. No operand is known to the compiler.

use std::hint::black_box;

/// Folds what an operation gave, and whether it gave anything.
#[derive(Default)]
struct Seen(u64, u32);

impl Seen {
    fn word(&mut self, word: u64) {
        self.0 = (self.0 ^ word).wrapping_mul(0x0000_0100_0000_01b3).rotate_left(23);
    }

    fn wide(&mut self, word: u128) {
        self.word(word as u64);
        self.word((word >> 64) as u64);
    }

    fn maybe(&mut self, word: Option<u128>) {
        match word {
            Some(word) => {
                self.1 += 1;
                self.wide(word);
            }
            None => self.word(0x5eed),
        }
    }
}

macro_rules! pairs {
    ($t:ident, $values:expr, $($name:literal: |$a:ident, $b:ident| $made:expr;)*) => {$({
        #[inline(never)]
        fn operation($a: $t, $b: $t) -> Option<u128> { $made }

        let mut seen = Seen::default();
        for a in $values {
            for b in $values {
                seen.maybe(operation(black_box(a), black_box(b)));
            }
        }
        println!("{} {} {:016x} {}", stringify!($t), $name, seen.0, seen.1);
    })*};
}

macro_rules! integers {
    ($n:expr, $($t:ident)*) => {$({
        let values = [$t::MIN, $t::MIN + 1, 0, 1, 2, 7, $t::MAX / 2, $t::MAX - 1, $t::MAX, (!0u8) as $t, $n as $t,
                      ($n as $t).wrapping_mul($t::MAX / 5 + 2)];
        pairs! {$t, values,
            "add": |a, b| a.checked_add(b).map(|it| it as u128);
            "sub": |a, b| a.checked_sub(b).map(|it| it as u128);
            "mul": |a, b| a.checked_mul(b).map(|it| it as u128);
            "div": |a, b| a.checked_div(b).map(|it| it as u128);
            "rem": |a, b| a.checked_rem(b).map(|it| it as u128);
            "plain": |a, b| {
                // The operators themselves, wherever they don't panic.
                let sum = if a.checked_add(b).is_some() { a + b } else { 1 };
                let less = if a.checked_sub(b).is_some() { a - b } else { 2 };
                let times = if a.checked_mul(b).is_some() { a * b } else { 3 };
                let (over, left) = if a.checked_div(b).is_some() { (a / b, a % b) } else { (4, 5) };
                Some((sum ^ less.rotate_left(1) ^ times.rotate_left(2) ^ over.rotate_left(3) ^ left.rotate_left(4)) as u128)
            };
            "wrapped": |a, b| Some((a.wrapping_add(b) ^ a.wrapping_sub(b).rotate_left(1) ^ a.wrapping_mul(b).rotate_left(2)) as u128);
            "flagged": |a, b| {
                let ((sum, over), (less, under), (times, beyond)) = (a.overflowing_add(b), a.overflowing_sub(b), a.overflowing_mul(b));
                Some((sum ^ less.rotate_left(1) ^ times.rotate_left(2)) as u128 ^ (over as u128 | (under as u128) << 1 | (beyond as u128) << 2))
            };
            "clamped": |a, b| Some((a.saturating_add(b) ^ a.saturating_sub(b).rotate_left(1) ^ a.saturating_mul(b).rotate_left(2)) as u128);
            "euclid": |a, b| Some(a.checked_div_euclid(b)? as u128 ^ (a.checked_rem_euclid(b)? as u128) << 1);
            "shifts": |a, b| {
                let by = b as u32 % $t::BITS;
                Some(((a << by) ^ (a >> by).rotate_left(1)) as u128)
            };
            "too far": |a, b| Some(a.checked_shl(b as u32)? as u128 ^ (a.checked_shr(b as u32)? as u128) << 1);
            "order": |a, b| Some((a.cmp(&b) as i8 as u8) as u128 | ((a < b) as u128) << 8 | ((a >= b) as u128) << 9 | (a.min(b) as u128) << 10 ^ a.max(b) as u128);
            "bits": |a, b| Some(((a & b).count_ones() | (a | b).leading_zeros() << 8 | (a ^ b).trailing_zeros() << 16) as u128
                                ^ (a.swap_bytes() ^ b.reverse_bits()) as u128);
            "powers": |a, b| a.checked_pow(b as u32 % 9).map(|it| it as u128);
            "distance": |a, b| Some(a.abs_diff(b) as u128);
        }
    })*};
}

macro_rules! signed {
    ($n:expr, $($t:ident)*) => {$({
        let values = [$t::MIN, $t::MIN + 1, -1, 0, 1, $t::MAX, $n as $t, ($n as $t).wrapping_neg()];
        pairs! {$t, values,
            "negated": |a, b| Some(a.checked_neg()? as u128 ^ b.wrapping_neg() as u128 ^ (b.saturating_neg() as u128) << 1);
            "absolute": |a, b| Some(a.checked_abs()? as u128 ^ b.unsigned_abs() as u128 ^ (b.wrapping_abs() as u128) << 1);
            "signs": |a, b| Some(a.signum() as u128 ^ (b.is_negative() as u128) << 1 ^ (a.is_positive() as u128) << 2);
        }
    })*};
}

macro_rules! floats {
    ($n:expr, $($t:ident $bits:ident)*) => {$({
        let least = $t::from_bits(1);
        let values = [0.0, -0.0, 1.0, -1.0, 1.5, least, -least, $t::MIN_POSITIVE, $t::MAX, $t::MIN, $t::EPSILON, $t::INFINITY,
                      $t::NEG_INFINITY, $t::NAN, $n as $t / 3.0, -($n as $t) * 1e9];
        // Rust leaves a NaN's sign and payload open, so they all count as one.
        fn bits(it: $t) -> u128 { if it.is_nan() { 0x7a7a } else { it.to_bits() as u128 } }
        pairs! {$t, values,
            "sums": |a, b| Some(bits(a + b) ^ bits(a - b) << 64);
            "products": |a, b| Some(bits(a * b) ^ bits(a / b) << 64);
            "remainder": |a, b| Some(bits(a % b));
            "order": |a, b| Some((a < b) as u128 | ((a <= b) as u128) << 1 | ((a > b) as u128) << 2 | ((a >= b) as u128) << 3
                                 | ((a == b) as u128) << 4 | ((a != b) as u128) << 5 | (a.partial_cmp(&b).map_or(7, |it| it as i8 as u8) as u128) << 8);
            // Which zero they give is open too.
            "ends": |a, b| Some(bits(a.min(b) + 0.0) ^ bits(a.max(b) + 0.0) << 64);
            "parts": |a, b| Some(bits(a.trunc() + b.floor()) ^ bits(a.ceil() - b.round()) << 64);
            "roots": |a, b| Some(bits(a.sqrt()) ^ bits(b.abs().sqrt()) << 64);
            "fused": |a, b| Some(bits(a.mul_add(b, 0.1)) ^ bits(b.mul_add(b, -a)) << 64);
            "signs": |a, b| Some(bits(a.copysign(1.0)) ^ (a.is_finite() as u128) << 1 ^ (b.is_infinite() as u128) << 2 ^ bits(-b) << 64);
        }
        // The operands may still be in registers from the operations before.
        let mut total: $t = 0.0;
        for a in values {
            for b in values {
                let (sum, product) = (black_box(a) + b, a * black_box(b));
                let kept = if sum < product { sum } else { product };
                if kept.is_finite() { total = total * 0.5 + kept.abs().min(1e6); }
            }
        }
        println!("{} kept {:x}", stringify!($t), total.to_bits() as $bits);
    })*};
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    integers!(n, u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize);
    signed!(n, i8 i16 i32 i64 i128 isize);
    floats!(n, f32 u32 f64 u64);
}
