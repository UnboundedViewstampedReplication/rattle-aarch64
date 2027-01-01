// SPDX-License-Identifier: Apache-2.0

//! Which impl runs, for each type, method and way to call it.
//!
//! An answer is `type * 10000 + method * 100 + state`, so a wrong impl, a wrong method and a wrong object all show.
//! The number on the command line chooses the objects, and no function here is told which one it gets.

use std::rc::Rc;
use std::sync::Arc;

fn answer(kind: u32, method: u32, state: u32) -> u32 {
    kind * 10_000 + method * 100 + state
}

trait Root {
    fn root(&self) -> u32;

    fn step(&mut self);

    /// Three types replace it. The rest run this, which calls back into the type.
    fn by_default(&self) -> u32 {
        self.root() + 100
    }
}

trait Left: Root {
    fn left(&self) -> u32;

    fn same_name(&self) -> u32;
}

trait Right: Root {
    fn right(&self) -> u32;

    fn same_name(&self) -> u32;
}

trait Tagged<T> {
    fn tagged(&self, value: T) -> u32;
}

trait Middle: Left + Right {
    fn middle(&self) -> u32;
}

/// `Root` is above it by two ways, and `Tagged` with two arguments.
trait Leaf: Middle + Tagged<u8> + Tagged<u16> {
    fn leaf(&self) -> u32;

    /// It gets the box itself, and moves the object out.
    fn taken(self: Box<Self>) -> u32;
}

/// Prints when it goes, so a drop through the wrong table shows too.
struct Loud(u32);

impl Drop for Loud {
    fn drop(&mut self) {
        println!("dropped {}", self.0);
    }
}

/// One byte.
struct Small(u8);

/// Larger and more aligned, so an object's data is far from its box's start.
#[repr(align(64))]
struct Wide {
    before: [u64; 9],
    state: u32,
    loud: Loud,
}

/// It has no bytes.
struct Empty;

/// It has a destructor and a heap block of its own.
struct Named {
    name: String,
    loud: Loud,
}

/// A generic one, whose impls call those of what it holds.
struct Around<T>(u16, T);

macro_rules! kind {
    ($name:ident, $kind:expr, $self:ident => $state:expr, $step:block, $taken:expr) => {
        impl Left for $name {
            fn left(&$self) -> u32 { answer($kind, 3, $state) }
            fn same_name(&$self) -> u32 { answer($kind, 4, $state) }
        }
        impl Right for $name {
            fn right(&$self) -> u32 { answer($kind, 5, $state) }
            fn same_name(&$self) -> u32 { answer($kind, 6, $state) }
        }
        impl Middle for $name {
            fn middle(&$self) -> u32 { answer($kind, 7, $state) }
        }
        impl Tagged<u8> for $name {
            fn tagged(&$self, value: u8) -> u32 { answer($kind, 8, $state) + value as u32 }
        }
        impl Tagged<u16> for $name {
            fn tagged(&$self, value: u16) -> u32 { answer($kind, 9, $state) + value as u32 }
        }
        impl Leaf for $name {
            fn leaf(&$self) -> u32 { answer($kind, 10, $state) }
            fn taken($self: Box<Self>) -> u32 { $taken }
        }
    };
}

impl Root for Small {
    fn root(&self) -> u32 { answer(1, 1, self.0 as u32) }
    fn step(&mut self) { self.0 += 1; }
}
kind!(Small, 1, self => self.0 as u32, {}, answer(1, 11, self.0 as u32));

impl Root for Wide {
    fn root(&self) -> u32 { answer(2, 1, self.state + self.before[8] as u32) }
    fn step(&mut self) { self.state += 2; }
    fn by_default(&self) -> u32 { answer(2, 12, self.state) }
}
kind!(Wide, 2, self => self.state, {}, {
    let Wide { before, state, loud } = *self;
    println!("took {}", loud.0);
    answer(2, 11, state + before[0] as u32)
});

impl Root for Empty {
    fn root(&self) -> u32 { answer(3, 1, 0) }
    fn step(&mut self) {}
    fn by_default(&self) -> u32 { answer(3, 12, 0) }
}
kind!(Empty, 3, self => 0, {}, answer(3, 11, 0));

impl Root for Named {
    fn root(&self) -> u32 { answer(4, 1, self.name.len() as u32) }
    fn step(&mut self) { self.name.push_str("xyz"); }
}
kind!(Named, 4, self => self.name.len() as u32, {}, answer(4, 11, self.name.len() as u32 + self.loud.0 % 2));

impl<T: Leaf> Root for Around<T> {
    fn root(&self) -> u32 { self.1.root() + 50_000 }
    fn step(&mut self) { self.1.step(); self.0 += 1; }
    fn by_default(&self) -> u32 { self.1.by_default() + 50_000 + self.0 as u32 % 2 }
}
impl<T: Leaf> Left for Around<T> {
    fn left(&self) -> u32 { self.1.left() + 50_000 }
    fn same_name(&self) -> u32 { Left::same_name(&self.1) + 50_000 }
}
impl<T: Leaf> Right for Around<T> {
    fn right(&self) -> u32 { self.1.right() + 50_000 }
    fn same_name(&self) -> u32 { Right::same_name(&self.1) + 50_000 }
}
impl<T: Leaf> Middle for Around<T> {
    fn middle(&self) -> u32 { self.1.middle() + 50_000 }
}
impl<T: Leaf> Tagged<u8> for Around<T> {
    fn tagged(&self, value: u8) -> u32 { Tagged::<u8>::tagged(&self.1, value) + 50_000 }
}
impl<T: Leaf> Tagged<u16> for Around<T> {
    fn tagged(&self, value: u16) -> u32 { Tagged::<u16>::tagged(&self.1, value) + 50_000 }
}
impl<T: Leaf> Leaf for Around<T> {
    fn leaf(&self) -> u32 { self.1.leaf() + 50_000 }
    fn taken(self: Box<Self>) -> u32 {
        let Around(steps, inner) = *self;
        Box::new(inner).taken() + 50_000 + steps as u32 % 2
    }
}

/// One object's answers: `root`, `left` and its `same_name`, `right` and its `same_name`, `middle`, `tagged` by a
/// `u8` and by a `u16`, `leaf` and `by_default`.
type Answers = [u32; 10];

const KINDS: usize = 6;

fn object(kind: usize, n: u32) -> Box<dyn Leaf> {
    match kind % KINDS {
        0 => Box::new(Small((n % 50) as u8)),
        1 => Box::new(Wide { before: [0; 9], state: n % 40, loud: Loud(n) }),
        2 => Box::new(Empty),
        3 => Box::new(Named { name: "abc".repeat((n % 5) as usize + 1), loud: Loud(n + 1) }),
        4 => Box::new(Around(0, Small((n % 30) as u8 + 1))),
        _ => Box::new(Around(1, Wide { before: [0; 9], state: n % 20 + 1, loud: Loud(n + 2) })),
    }
}

// What each kind of pointer to an object answers. None of them is inlined, so each gets a table that it doesn't know.

#[inline(never)]
fn as_root(it: &dyn Root) -> u32 { it.root() }
#[inline(never)]
fn as_root_default(it: &dyn Root) -> u32 { it.by_default() }
#[inline(never)]
fn as_left(it: &dyn Left) -> (u32, u32) { (it.left(), it.same_name()) }
#[inline(never)]
fn as_right(it: &dyn Right) -> (u32, u32) { (it.right(), it.same_name()) }
#[inline(never)]
fn as_middle(it: &dyn Middle) -> u32 { it.middle() }
#[inline(never)]
fn as_byte(it: &dyn Tagged<u8>, value: u8) -> u32 { it.tagged(value) }
#[inline(never)]
fn as_half(it: &dyn Tagged<u16>, value: u16) -> u32 { it.tagged(value) }
#[inline(never)]
fn as_leaf(it: &dyn Leaf) -> u32 { it.leaf() }

/// By one generic bound, whose supertraits give the rest. `T` is a known type here, and never a `dyn`.
#[inline(never)]
fn by_bound<T: Leaf>(it: &T) -> Answers {
    [it.root(), it.left(), Left::same_name(it), it.right(), Right::same_name(it), it.middle(),
     Tagged::<u8>::tagged(it, 1), Tagged::<u16>::tagged(it, 2), it.leaf(), it.by_default()]
}

/// The methods that the lowest trait has from above, each by the object itself.
#[inline(never)]
fn by_object(it: &dyn Leaf) -> Answers {
    [it.root(), it.left(), Left::same_name(it), it.right(), Right::same_name(it), it.middle(),
     as_byte(it, 1), as_half(it, 2), it.leaf(), it.by_default()]
}

/// From the lowest trait straight to each of the others.
#[inline(never)]
fn by_one_upcast(it: &dyn Leaf) -> Answers {
    let ((left, left_name), (right, right_name)) = (as_left(it), as_right(it));
    [as_root(it), left, left_name, right, right_name, as_middle(it), as_byte(it, 1), as_half(it, 2), as_leaf(it),
     as_root_default(it)]
}

/// One trait at a time, and to `Root` by both ways.
#[inline(never)]
fn by_steps(it: &dyn Leaf) -> Answers {
    let middle: &dyn Middle = it;
    let left: &dyn Left = middle;
    let right: &dyn Right = middle;
    let (from_left, from_right): (&dyn Root, &dyn Root) = (left, right);
    assert_eq!(from_left.root(), from_right.root());
    [from_left.root(), left.left(), left.same_name(), right.right(), right.same_name(), middle.middle(),
     as_byte(it, 1), as_half(it, 2), it.leaf(), from_right.by_default()]
}

/// The upcast is in generic code, from a type that only the caller knows.
#[inline(never)]
fn erased<'a, T: Leaf + 'a>(it: &'a T) -> (&'a dyn Root, &'a dyn Right, &'a dyn Leaf) {
    (it, it, it)
}

#[inline(never)]
fn by_erasing<T: Leaf>(it: &T) -> Answers {
    let (root, right, leaf) = erased(it);
    let ((left, left_name), (own, own_name)) = (as_left(leaf), as_right(right));
    [root.root(), left, left_name, own, own_name, as_middle(leaf), as_byte(leaf, 1), as_half(leaf, 2), leaf.leaf(),
     root.by_default()]
}

/// A pointer to an object as a type argument, by an impl for the box.
impl Root for Box<dyn Root> {
    fn root(&self) -> u32 { (**self).root() }
    fn step(&mut self) { (**self).step(); }
    fn by_default(&self) -> u32 { (**self).by_default() }
}

struct Pair<A, B>(A, B);

impl<A: Root, B: Root> Pair<A, B> {
    #[inline(never)]
    fn both(&mut self) -> (u32, u32) {
        self.0.step();
        self.1.step();
        (self.0.root(), self.1.by_default())
    }
}

fn known(n: u32) {
    let show = |route: &str, kind: u32, seen: Answers| println!("{route} {kind} {seen:?}");
    macro_rules! of {
        ($kind:expr, $it:expr) => {{
            let it = $it;
            show("bound", $kind, by_bound(&it));
            show("erased", $kind, by_erasing(&it));
        }};
    }
    of!(0, Small((n % 50) as u8));
    of!(1, Wide { before: [0; 9], state: n % 40, loud: Loud(n) });
    of!(2, Empty);
    of!(3, Named { name: "abc".repeat((n % 5) as usize + 1), loud: Loud(n + 1) });
    of!(4, Around(0, Small((n % 30) as u8 + 1)));
    of!(5, Around(1, Wide { before: [0; 9], state: n % 20 + 1, loud: Loud(n + 2) }));
}

fn borrowed(n: u32) {
    for kind in 0..KINDS {
        let it = object(kind, n);
        println!("object {kind} {:?}", by_object(&*it));
        println!("upcast {kind} {:?}", by_one_upcast(&*it));
        println!("steps {kind} {:?}", by_steps(&*it));
    }
}

/// A change through the upcast has to reach the object.
fn mutable(n: u32) {
    for place in 0..KINDS {
        let mut it = object(place + n as usize, n);
        {
            let leaf: &mut dyn Leaf = &mut *it;
            leaf.step();
            let right: &mut dyn Right = leaf;
            right.step();
            let root: &mut dyn Root = right;
            root.step();
            println!("mutable {place} {}", root.root());
        }
        println!("mutable {place} {:?}", by_steps(&*it));
    }
}

/// O3 leaves such a call, which takes the box itself, to the baseline generator. So it is alone here.
#[inline(never)]
fn take(it: Box<dyn Leaf>) -> u32 { it.taken() }

fn owned(n: u32) {
    for place in 0..KINDS {
        let kind = place + n as usize;
        let middle: Box<dyn Middle> = object(kind, n);
        let right: Box<dyn Right> = middle;
        let seen = as_right(&*right);
        let root: Box<dyn Root> = right;
        println!("boxed {place} {seen:?} {}", root.root());
        drop(root);
        println!("taken {place} {}", take(object(kind, n + 1)));
        // An upcast that is dropped at once, and one that skips each trait between.
        let _unused: Box<dyn Tagged<u16>> = object(kind, n + 3);
    }
}

fn counted(n: u32) {
    let small: Rc<dyn Leaf> = Rc::new(Small((n % 9) as u8));
    let wide: Rc<dyn Leaf> = Rc::new(Around(1, Wide { before: [0; 9], state: n % 7, loud: Loud(n + 4) }));
    for (place, it) in [small, wide].into_iter().enumerate() {
        let middle: Rc<dyn Middle> = it.clone();
        let root: Rc<dyn Root> = middle.clone();
        let half: Rc<dyn Tagged<u16>> = it;
        println!("counted {place} {} {} {}", middle.middle(), root.root(), half.tagged(3));
        drop(middle);
        drop(half);
        println!("counted {place} {} last", root.by_default());
    }

    let shared: Arc<dyn Leaf + Send + Sync> = Arc::new(Wide { before: [0; 9], state: n % 7, loud: Loud(n + 5) });
    let left: Arc<dyn Left + Send + Sync> = shared.clone();
    drop(shared);
    let there = std::thread::spawn(move || {
        let root: Arc<dyn Root + Send + Sync> = left.clone();
        (as_left(&*left), root.by_default())
    });
    println!("shared {:?}", there.join().unwrap());
}

fn held(n: u32) {
    for place in 0..KINDS {
        let (one, other): (Box<dyn Root>, Box<dyn Root>) = (object(place, n), object(place + n as usize + 1, n + 6));
        println!("held {place} {:?}", Pair(one, Pair2(Empty, other)).both());
    }
}

/// An impl whose bounds are met by a known type and by a box.
struct Pair2<A, B>(A, B);

impl<A: Root, B: Root> Root for Pair2<A, B> {
    fn root(&self) -> u32 { self.0.root() + self.1.root() }
    fn step(&mut self) { self.0.step(); self.1.step(); self.1.step(); }
}

/// The method as a value, and the upcast in a closure that a library function calls.
fn passed(n: u32) {
    let all: Vec<Box<dyn Leaf>> = (0..KINDS).map(|kind| object(kind + n as usize, n + 7)).collect();
    let roots: Vec<&dyn Root> = all.iter().map(|it| -> &dyn Root { &**it }).collect();
    let calls: [fn(&dyn Root) -> u32; 2] = [as_root, as_root_default];
    for (place, it) in roots.iter().enumerate() {
        println!("passed {place} {} {}", calls[(place + n as usize) % 2](*it), calls[(place + n as usize + 1) % 2](*it));
    }
    let largest = roots.iter().map(|it| it.root()).max();
    println!("passed {largest:?} {}", all.iter().map(|it| it.leaf()).sum::<u32>());
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    known(n);
    borrowed(n);
    mutable(n);
    owned(n);
    counted(n);
    held(n);
    passed(n);
}
