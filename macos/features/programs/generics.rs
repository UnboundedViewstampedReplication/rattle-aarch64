// SPDX-License-Identifier: Apache-2.0

//! Dispatch by type arguments: associated types and constants, defaults, blanket impls, const parameters, closures and
//! values of many sizes. The baseline shares one copy of generic code, and an optimized build makes one for each type.

use std::fmt::Debug;
use std::ops::{Add, Mul};

/// A number whose double has another type.
trait Unit: Copy + Debug + PartialOrd {
    const WIDTH: u32;
    const NAME: &'static str;
    type Wide: Unit;

    fn make(from: u32) -> Self;

    fn widen(self) -> Self::Wide;

    fn low(self) -> u64;

    /// Replaced by one type only.
    fn weight(self) -> u64 {
        self.low() * Self::WIDTH as u64 + Self::NAME.len() as u64
    }
}

macro_rules! unit {
    ($t:ident, $wide:ident, $name:literal $($more:item)*) => {
        impl Unit for $t {
            const WIDTH: u32 = $t::BITS;
            const NAME: &'static str = $name;
            type Wide = $wide;

            fn make(from: u32) -> $t { from as $t }
            fn widen(self) -> $wide { self as $wide * 3 as $wide }
            fn low(self) -> u64 { self as u64 }
            $($more)*
        }
    };
}

unit!(u8, u16, "byte");
unit!(u16, u32, "half" fn weight(self) -> u64 { self as u64 ^ 0xffff });
unit!(u32, u64, "word");
unit!(u64, u128, "double");
unit!(u128, u128, "quad");

/// Two steps of associated types, so the last calls are of a type that only the impls name.
#[inline(never)]
fn widened<T: Unit>(from: u32) -> (String, u64, u32) {
    let it = T::make(from);
    let twice = it.widen().widen();
    (format!("{it:?} {:?} {twice:?}", it.widen()), twice.weight(), <<T::Wide as Unit>::Wide as Unit>::WIDTH)
}

/// One impl for every `Unit`, beside others for each type of argument.
trait Describe<Style> {
    fn describe(&self, style: Style) -> String;
}

struct Plain;
struct Counted(u32);

impl<T: Unit> Describe<Plain> for T {
    fn describe(&self, _style: Plain) -> String { format!("{}:{:?}", T::NAME, self) }
}
impl<T: Unit> Describe<Counted> for T {
    fn describe(&self, style: Counted) -> String { format!("{}*{}", T::WIDTH, style.0) }
}
impl Describe<bool> for u8 {
    fn describe(&self, style: bool) -> String { format!("{style} {self}") }
}

#[inline(never)]
fn described<T>(it: T, count: u32) -> String
where
    T: Describe<Plain> + Describe<Counted>,
{
    it.describe(Plain) + " " + &it.describe(Counted(count))
}

// Values of many sizes and alignments, moved around by code that knows none of them.

#[derive(Clone, Copy, Debug, PartialEq)]
struct Odd([u8; 3]);

#[derive(Clone, Copy, Debug, PartialEq)]
#[repr(align(16))]
struct Aligned(u8);

#[derive(Clone, Debug, PartialEq)]
struct Big {
    words: [u32; 20],
    name: String,
}

#[inline(never)]
fn turned<T>(a: T, b: T, c: T) -> (T, T, T) {
    let mut all = [Some(a), Some(b), Some(c)];
    all.swap(0, 2);
    let last = all[2].take();
    all.swap(1, 2);
    (last.unwrap(), all[2].take().unwrap(), all[0].take().unwrap())
}

#[inline(never)]
fn chosen<T: PartialEq + Clone + Debug>(of: &[T], n: u32) -> String {
    let (a, b, c) = turned(of[0].clone(), of[1].clone(), of[2].clone());
    assert!(a == of[0] && b == of[1] && c == of[2]);
    let mut kept = vec![a, b, c];
    kept.rotate_left(n as usize % 3);
    kept.push(of[n as usize % 3].clone());
    kept.dedup();
    format!("{kept:?}")
}

struct Grid<const ROWS: usize, const COLUMNS: usize>([[u32; COLUMNS]; ROWS]);

impl<const ROWS: usize, const COLUMNS: usize> Grid<ROWS, COLUMNS> {
    fn filled(start: u32) -> Self {
        let mut all = [[0; COLUMNS]; ROWS];
        for row in 0..ROWS {
            for column in 0..COLUMNS {
                all[row][column] = start + (row * 10 + column) as u32;
            }
        }
        Grid(all)
    }

    #[inline(never)]
    fn turned(&self) -> Grid<COLUMNS, ROWS> {
        let mut all = [[0; ROWS]; COLUMNS];
        for row in 0..ROWS {
            for column in 0..COLUMNS {
                all[column][row] = self.0[row][column];
            }
        }
        Grid(all)
    }

    fn times<const DEPTH: usize>(&self, other: &Grid<COLUMNS, DEPTH>) -> Grid<ROWS, DEPTH> {
        let mut all = [[0u32; DEPTH]; ROWS];
        for row in 0..ROWS {
            for column in 0..DEPTH {
                for middle in 0..COLUMNS {
                    all[row][column] = all[row][column].wrapping_add(self.0[row][middle].wrapping_mul(other.0[middle][column]));
                }
            }
        }
        Grid(all)
    }
}

/// An operator by a bound, in a type of ours and in numbers.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Complex<T>(T, T);

impl<T: Add<Output = T>> Add for Complex<T> {
    type Output = Self;
    fn add(self, other: Self) -> Self { Complex(self.0 + other.0, self.1 + other.1) }
}

impl<T: Copy + Mul<Output = T> + Add<Output = T> + std::ops::Neg<Output = T>> Mul for Complex<T> {
    type Output = Self;
    fn mul(self, other: Self) -> Self {
        Complex(self.0 * other.0 + -(self.1 * other.1), self.0 * other.1 + self.1 * other.0)
    }
}

#[inline(never)]
fn power<T: Copy + Mul<Output = T>>(it: T, times: u32) -> T {
    let mut all = it;
    for _ in 0..times {
        all = all * it;
    }
    all
}

#[inline(never)]
fn total<T: Add<Output = T> + Copy>(all: &[T], first: T) -> T {
    all.iter().fold(first, |sum, it| sum + *it)
}

// Closures and functions as type arguments, and as values of one type.

#[inline(never)]
fn applied<F: FnMut(u32) -> u32>(mut step: F, times: u32) -> u32 {
    let mut value = 1;
    for round in 0..times {
        value = step(value ^ round);
    }
    value
}

fn after<A, B, C>(first: impl Fn(A) -> B, second: impl Fn(B) -> C) -> impl Fn(A) -> C {
    move |it| second(first(it))
}

fn by_type<T: Unit>(from: u32) -> u64 {
    T::make(from).weight()
}

/// A sequence of ours, with the library's adapters around it.
struct Countdown<T> {
    left: u32,
    make: fn(u32) -> T,
}

impl<T> Iterator for Countdown<T> {
    type Item = T;

    fn next(&mut self) -> Option<T> {
        self.left = self.left.checked_sub(1)?;
        Some((self.make)(self.left))
    }
}

/// Two traits that call each other, by one parameter.
trait Even {
    fn is_even(&self, left: u32) -> bool;
}

trait Uneven: Even {
    fn is_uneven(&self, left: u32) -> bool {
        left != 0 && self.is_even(left - 1)
    }
}

struct Steps(u32);

impl Even for Steps {
    fn is_even(&self, left: u32) -> bool { left == 0 || in_turn(self, left - 1) }
}

impl Uneven for Steps {}

#[inline(never)]
fn in_turn<T: Uneven>(it: &T, left: u32) -> bool {
    it.is_uneven(left)
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    println!("{:?}", widened::<u8>(n % 80));
    println!("{:?}", widened::<u16>(n % 7000));
    println!("{:?}", widened::<u32>(n));
    println!("{:?}", widened::<u64>(n));
    println!("{:?}", widened::<u128>(n));
    println!("{} {}", described(n as u8, n), described(n as u128 + 1, 2));
    println!("{}", (n as u8).describe(n % 2 == 0));

    println!("{}", chosen(&[(), (), ()], n));
    println!("{}", chosen(&[n as u8, 2, 3], n));
    println!("{}", chosen(&[Odd([1, 2, n as u8]), Odd([4, 5, 6]), Odd([7, 8, 9])], n));
    println!("{}", chosen(&[Aligned(n as u8), Aligned(8), Aligned(9)], n));
    println!("{}", chosen(&[n as f64 / 4.0, -0.0, f64::MAX], n));
    println!("{}", chosen(&[u128::MAX - n as u128, 1 << 64, 3], n));
    println!("{}", chosen(&["", "two", "a longer text"], n));
    let big = |word: u32| Big { words: [word; 20], name: word.to_string() };
    println!("{}", chosen(&[big(n), big(n + 1), big(7)], n));

    let grid = Grid::<2, 5>::filled(n);
    println!("{:?} {:?}", grid.turned().0, grid.times(&grid.turned()).0);
    println!("{:?}", Grid::<3, 1>::filled(1).times(&Grid::<1, 4>::filled(n)).0);

    println!("{:?}", power(Complex(n as i64 % 9, -2), 9));
    println!("{:?}", power(Complex(0.5f32, n as f32 / 8.0), 5));
    println!("{} {}", power(1.5f64, n % 40), power(3u64, n % 38));
    println!("{:?}", total(&[Complex(1u8, 2), Complex(3, 4)], Complex(n as u8 / 2, 0)));

    let mut seen = 0u32;
    println!("{}", applied(|it| { seen += 1; it.rotate_left(5) ^ seen }, n % 100));
    println!("{seen} {}", applied(u32::count_ones, 3));
    let shown = after(|it: u32| it as f64 / 2.0, |it| format!("<{it}>"));
    println!("{}", after(&shown, |it| it.len())(n));
    let kinds: [(&str, fn(u32) -> u64); 5] = [("u8", by_type::<u8>), ("u16", by_type::<u16>), ("u32", by_type::<u32>),
        ("u64", by_type::<u64>), ("u128", by_type::<u128>)];
    for place in 0..kinds.len() {
        let (name, call) = kinds[(place + n as usize) % kinds.len()];
        println!("{name} {}", call(n));
    }

    let words = Countdown { left: n % 12 + 3, make: |it| it.to_string() };
    println!("{:?}", words.zip(Countdown { left: 9, make: Odd2::from }).skip(1).step_by(2).collect::<Vec<_>>());
    let mut halves: Vec<Option<u16>> = Countdown { left: 8, make: |it| u8::try_from(it * 50).ok().map(u16::from) }.collect();
    halves.sort_by_key(|it| it.map(|it| it % 7));
    println!("{halves:?}");
    println!("{} {}", in_turn(&Steps(0), n), Steps(1).is_even(n));
}

#[derive(Debug)]
struct Odd2(#[allow(dead_code)] u32);

impl From<u32> for Odd2 {
    fn from(it: u32) -> Odd2 { Odd2(it * 2 + 1) }
}
