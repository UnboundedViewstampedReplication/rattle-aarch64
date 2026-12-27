// SPDX-License-Identifier: Apache-2.0

//! Calls through a `dyn` that Rust doesn't have: generic methods, and a method that puts its object into another type
//! each time, so that the program has no last type. For rustc, `hidden.twin` takes the place of the marked lines,
//! with an `enum` instead of the `dyn`. The rest of the text is the same.

trait Described {
    fn text(&self) -> String;
}

/// Where a stage sends its numbers.
trait Sink {
    const OFFSET: i64;

    fn take(&mut self, value: i64);
}

/// A stage of a calculation, which makes one or more numbers from one.
trait Stage: Described {
    /// How many numbers the sink got.
    fn feed<S: Sink>(&self, value: i64, sink: &mut S) -> usize;

    /// `Repeat` replaces it. The rest run this, which calls back into the type.
    fn table<T, F: Fn(i64) -> T>(&self, values: &[i64], make: &F) -> Vec<T> {
        let mut all = Gathered(Vec::new());
        for value in values {
            self.feed(*value, &mut all);
        }
        all.0.into_iter().map(make).collect()
    }

    fn repeated(self: Box<Self>, times: u8) -> Held;

    fn retired(self: Box<Self>) -> i64;
}

// Replaced for rustc, from here
type Held = Box<dyn Stage>;

trait Holdable: Stage + 'static {}

impl<T: Stage + 'static> Holdable for T {}

fn held<T: Holdable>(it: T) -> Held {
    Box::new(it)
}
// to here.

struct Scale(i32);

/// Its size and alignment differ from those of the others, and it has a destructor.
#[repr(align(64))]
struct Clamp {
    low: i64,
    name: String,
    high: i64,
}

struct Chain(Vec<Held>);

struct Repeat<T>(u8, T);

impl Described for Scale {
    fn text(&self) -> String { format!("x{}", self.0) }
}

impl Stage for Scale {
    fn feed<S: Sink>(&self, value: i64, sink: &mut S) -> usize {
        sink.take(value * self.0 as i64 % 1_000_003 + S::OFFSET);
        1
    }

    fn repeated(self: Box<Self>, times: u8) -> Held { held(Repeat(times, *self)) }

    fn retired(self: Box<Self>) -> i64 { self.0 as i64 }
}

impl Described for Clamp {
    fn text(&self) -> String { format!("{}={}..{}", self.name, self.low, self.high) }
}

impl Stage for Clamp {
    fn feed<S: Sink>(&self, value: i64, sink: &mut S) -> usize {
        sink.take(value.max(self.low).min(self.high));
        if value > self.high {
            sink.take(value - self.high + S::OFFSET);
            return 2;
        }
        1
    }

    fn repeated(self: Box<Self>, times: u8) -> Held { held(Repeat(times + 1, *self)) }

    fn retired(self: Box<Self>) -> i64 {
        let Clamp { low, name, high } = *self;
        high - low + name.len() as i64
    }
}

impl Described for Chain {
    fn text(&self) -> String { self.0.iter().map(|it| it.text()).collect::<Vec<_>>().join(" ") }
}

impl Stage for Chain {
    fn feed<S: Sink>(&self, value: i64, sink: &mut S) -> usize {
        let mut now = vec![value];
        for part in &self.0 {
            let mut next = Gathered(Vec::new());
            let count = now.iter().map(|it| part.feed(*it, &mut next)).sum::<usize>();
            assert_eq!(count, next.0.len());
            now = next.0;
        }
        for it in &now {
            sink.take(*it + S::OFFSET);
        }
        now.len()
    }

    fn repeated(self: Box<Self>, times: u8) -> Held { held(Repeat(times + 2, *self)) }

    fn retired(self: Box<Self>) -> i64 { self.0.into_iter().fold(7, |sum, it| sum * 3 + retire(it)) }
}

impl<T: Holdable> Described for Repeat<T> {
    fn text(&self) -> String { format!("{}({})", self.0, self.1.text()) }
}

impl<T: Holdable> Stage for Repeat<T> {
    fn feed<S: Sink>(&self, value: i64, sink: &mut S) -> usize {
        (0..self.0).map(|round| self.1.feed(value + round as i64, sink)).sum()
    }

    fn table<T2, F: Fn(i64) -> T2>(&self, values: &[i64], make: &F) -> Vec<T2> {
        self.1.table(values, &|value| make(value * 2 + self.0 as i64))
    }

    fn repeated(self: Box<Self>, times: u8) -> Held { held(Repeat(times, *self)) }

    fn retired(self: Box<Self>) -> i64 {
        let Repeat(times, inner) = *self;
        Box::new(inner).retired() * 10 + times as i64
    }
}

struct Gathered(Vec<i64>);

struct Mixed(u64, u32);

struct Written {
    most: Option<i64>,
    text: String,
}

impl Sink for Gathered {
    const OFFSET: i64 = 0;

    fn take(&mut self, value: i64) { self.0.push(value); }
}

impl Sink for Mixed {
    const OFFSET: i64 = 1000;

    fn take(&mut self, value: i64) {
        self.0 = self.0.wrapping_mul(0x100_0000_01b3) ^ value as u64;
        self.1 += 1;
    }
}

impl Sink for Written {
    const OFFSET: i64 = -7;

    fn take(&mut self, value: i64) {
        self.text += &format!("{value},");
        self.most = self.most.max(Some(value));
    }
}

// O3 leaves such calls, which take the box itself, to the baseline generator. So they are alone here.
#[inline(never)]
fn repeat(it: Held, times: u8) -> Held { it.repeated(times) }

#[inline(never)]
fn retire(it: Held) -> i64 { it.retired() }

#[inline(never)]
fn described(it: &dyn Described) -> usize {
    it.text().len()
}

#[inline(never)]
fn show(it: &Held, n: i64) {
    let (mut mixed, mut written) = (Mixed(1, 0), Written { most: None, text: String::new() });
    let counts = (it.feed(n, &mut mixed), it.feed(n - 3, &mut written));
    println!("{counts:?} {:#x} {} {:?} {}", mixed.0, mixed.1, written.most, written.text);
    println!("{:?}", it.table(&[n, 5], &|value| value as f32 / 2.0));
    println!("{:?}", it.table(&[-1, n, 40], &|value| (value % 3 == 0, value as u8)));
    println!("{} {}", it.text(), described(&**it));
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    let clamp = |name: &str, high: i64| held(Clamp { low: -2, name: name.to_string(), high });
    let inner = held(Chain(vec![held(Scale(3)), repeat(clamp("in", 20), 1)]));
    let mut stage = held(Chain(vec![clamp("first", 9), inner, held(Scale(n as i32 % 11 - 5))]));
    show(&stage, n as i64);
    // Each step gives the object a type that it didn't have before.
    for step in 0..n % 3 + 1 {
        stage = repeat(stage, step as u8 % 2 + 1);
    }
    show(&stage, n as i64 % 100);
    let mut scale = held(Scale(n as i32 + 2));
    for _ in 0..n % 4 {
        scale = repeat(scale, 2);
    }
    show(&scale, -4);
    println!("{} {}", retire(stage), retire(scale));
}
