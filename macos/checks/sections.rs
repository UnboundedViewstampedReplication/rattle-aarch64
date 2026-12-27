// SPDX-License-Identifier: Apache-2.0
// Statics of no bytes, each kind between two that have some. The same bytes go
// to both compilers.
use std::mem::{align_of_val, size_of_val};
use std::sync::atomic::{AtomicU32, Ordering};

#[repr(align(64))]
struct Wide([u8; 0]);

// Never written, so read-only.
static FIRST: [u8; 3] = [1, 2, 3];
static NO_BYTES: [u8; 0] = [];
static NO_WORDS: [u64; 0] = [];
static NO_NAMES: [&str; 0] = [];
static UNIT: () = ();
static WIDE: Wide = Wide([]);
static LAST: [u8; 5] = [4, 5, 6, 7, 8];

// Atomics can change, so writable. One starts with a value and the rest as zeros.
static STARTED: AtomicU32 = AtomicU32::new(7);
static BEFORE: AtomicU32 = AtomicU32::new(0);
static NO_COUNTS: [AtomicU32; 0] = [];
static AFTER: AtomicU32 = AtomicU32::new(0);

thread_local! {
    static NO_LOCALS: [u8; 0] = [];
}

fn show<T>(name: &str, value: &'static T) {
    let address = value as *const T as usize;
    println!("{name} {} {} {}", size_of_val(value), align_of_val(value), address % align_of_val(value));
    println!("at {name} {address:x}");
}

fn main() {
    show("FIRST", &FIRST);
    show("NO_BYTES", &NO_BYTES);
    show("NO_WORDS", &NO_WORDS);
    show("NO_NAMES", &NO_NAMES);
    show("UNIT", &UNIT);
    show("WIDE", &WIDE);
    show("LAST", &LAST);
    show("STARTED", &STARTED);
    show("BEFORE", &BEFORE);
    show("NO_COUNTS", &NO_COUNTS);
    show("AFTER", &AFTER);

    // The statics around the empty ones keep their values and stay apart.
    BEFORE.store(11, Ordering::Relaxed);
    AFTER.store(13, Ordering::Relaxed);
    STARTED.fetch_add(1, Ordering::Relaxed);
    let (before, after) = (BEFORE.load(Ordering::Relaxed), AFTER.load(Ordering::Relaxed));
    println!("{before} {after} {}", STARTED.load(Ordering::Relaxed));
    println!("{FIRST:?} {LAST:?}");
    println!("{NO_BYTES:?} {NO_WORDS:?} {NO_NAMES:?} {UNIT:?} {:?} {:?}", WIDE.0, NO_COUNTS);
    println!("{} {}", NO_BYTES.len() + NO_WORDS.len() + NO_NAMES.len(), NO_COUNTS.iter().count());
    println!("{}", NO_LOCALS.with(|none| none.len()));
}
