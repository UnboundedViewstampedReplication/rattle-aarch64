// SPDX-License-Identifier: Apache-2.0

//! What to write in place of each program in `refused/` that is valid Rust. So a refusal there is about the one thing
//! that the file shows, and not about the rest of what it needs.

use std::rc::{Rc, Weak};

trait Root {
    fn root(&self) -> u32;

    fn size(&self) -> usize;
}

trait Leaf: Root {}

struct Small(u8);

struct Wide([u32; 10]);

impl Root for Small {
    fn root(&self) -> u32 { self.0 as u32 + 1 }
    fn size(&self) -> usize { size_of::<Self>() }
}

impl Root for Wide {
    fn root(&self) -> u32 { self.0[7] + 2 }
    fn size(&self) -> usize { size_of::<Self>() }
}

impl Leaf for Small {}

impl Leaf for Wide {}

/// `impl_for_dyn`: the impl is for the pointer.
trait Doubled {
    fn doubled(&self) -> u32;
}

impl Doubled for &dyn Root {
    fn doubled(&self) -> u32 { self.root() * 2 }
}

/// `dyn_argument`: the pointer is the type argument.
impl Root for &dyn Root {
    fn root(&self) -> u32 { (**self).root() }
    fn size(&self) -> usize { (**self).size() }
}

#[inline(never)]
fn twice<T: Root + ?Sized>(it: &T) -> u32 {
    it.root() * 2 + 1
}

/// `weak_upcast`: the strong pointer has an upcast.
fn up(it: Weak<dyn Leaf>) -> Weak<dyn Root> {
    let strong: Rc<dyn Root> = it.upgrade().unwrap();
    Rc::downgrade(&strong)
}

/// `several_arguments`: an upcast chooses one.
trait Tagged<T> {
    fn tagged(&self, value: T) -> u32;
}

trait Both: Tagged<u8> + Tagged<u16> {}

impl Tagged<u8> for Small {
    fn tagged(&self, value: u8) -> u32 { value as u32 * 10 + self.0 as u32 }
}

impl Tagged<u16> for Small {
    fn tagged(&self, value: u16) -> u32 { value as u32 * 1000 + self.0 as u32 }
}

impl Both for Small {}

#[inline(never)]
fn chosen(it: &dyn Both) -> (u32, u32) {
    let (byte, half): (&dyn Tagged<u8>, &dyn Tagged<u16>) = (it, it);
    (byte.tagged(1), half.tagged(1))
}

/// `two_routes`: a method gives the other `dyn`.
trait Source {
    type Item;

    fn item(&self) -> Self::Item;
}

trait Left: Source {}

trait Right: Source {
    fn right(&self) -> u32;
}

trait Joined: Left + Right {
    fn as_right(&self) -> &dyn Right<Item = u8>;
}

impl Source for Small {
    type Item = u8;
    fn item(&self) -> u8 { self.0 ^ 1 }
}

impl Left for Small {}

impl Right for Small {
    fn right(&self) -> u32 { self.0 as u32 + 70 }
}

impl Joined for Small {
    fn as_right(&self) -> &dyn Right<Item = u8> { self }
}

#[inline(never)]
fn routed(it: &dyn Joined<Item = u8>) -> (u32, u8) {
    let right = it.as_right();
    (right.right(), right.item())
}

/// `many_traits`: this has the most that a `dyn` can list, 16 with `Drop` and itself.
macro_rules! traits {
    ($($name:ident $answer:literal)*) => {
        $(trait $name {
            fn run(&self) -> u32;
        }

        impl $name for Small {
            fn run(&self) -> u32 { $answer * 1000 + self.0 as u32 }
        })*

        trait Fifteen: $($name +)* {}

        impl Fifteen for Small {}

        /// Each by the lowest trait's table, and by one of its own after an upcast.
        #[inline(never)]
        fn all(it: &dyn Fifteen) -> [(u32, u32); 14] {
            [$((<_ as $name>::run(it), { let up: &dyn $name = it; up.run() })),*]
        }
    };
}

traits!(A 1 B 2 C 3 D 4 E 5 F 6 G 7 H 8 I 9 J 10 K 11 L 12 M 13 N 14);

/// `function_number`: the library compares two addresses.
fn one() -> u32 { 1 }

fn two() -> u32 { 2 }

/// `overlay`: the bytes of a number.
fn overlaid(whole: u32) -> [u8; 4] {
    whole.to_ne_bytes()
}

/// `packed`: the same bytes, written one after the other.
fn packed(byte: u8, word: u32) -> [u8; 5] {
    let mut all = [byte; 5];
    all[1..].copy_from_slice(&word.to_ne_bytes());
    all
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    let (small, wide) = (Small(n as u8), Wide([n; 10]));
    let both: [&dyn Root; 2] = if n % 2 == 0 { [&small, &wide] } else { [&wide, &small] };
    for it in both {
        println!("{} {} {}", it.doubled(), twice(&it), it.size());
    }
    let strong: Rc<dyn Leaf> = if n % 3 == 0 { Rc::new(Small(n as u8)) } else { Rc::new(Wide([n; 10])) };
    let weak = up(Rc::downgrade(&strong));
    println!("{:?} {}", weak.upgrade().map(|it| it.root()), Rc::strong_count(&strong));
    drop(strong);
    println!("{}", weak.upgrade().is_none());
    println!("{:?} {:?}", chosen(&small), routed(&small));
    println!("{:?}", all(&small));
    let other: fn() -> u32 = if n % 2 == 0 { one } else { two };
    println!("{} {}", std::ptr::fn_addr_eq(one as fn() -> u32, other), other());
    println!("{:?} {:?}", overlaid(n), packed(9, n));
}
