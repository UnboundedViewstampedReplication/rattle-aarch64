//! Calls the library from many threads at once, from a small stack, and hands buffers back to its
//! heap. With the argument `leak` it keeps the buffers, which the check of its memory must notice.

use std::sync::{Arc, Barrier};
use std::thread;

#[link(name = "shared", kind = "static")]
extern "C" {
    fn work(n: u64, deep: u64) -> u64;
    fn dropped() -> u64;
    fn make(len: usize, byte: u8) -> *mut u8;
    fn release(at: *mut u8, len: usize);
}

extern "C" {
    fn getrusage(who: i32, usage: *mut [i64; 18]) -> i32;
}

/// The most memory that this process has had, in MiB.
fn peak() -> i64 {
    let mut usage = [0; 18];
    assert_eq!(unsafe { getrusage(0, &mut usage) }, 0);
    usage[4] >> 20
}

const THREADS: u64 = 32;
const ROUNDS: u64 = 20;
const EXPECTED: u64 = 20_000 + 999 * 1000;
const LEN: usize = 1 << 20;
const BUFFERS: usize = 2000;

fn main() {
    let leak = std::env::args().nth(1).as_deref() == Some("leak");

    // The first calls are all at once, each on a small stack and with a recursion that needs more.
    let start = Arc::new(Barrier::new(THREADS as usize));
    for round in 0..ROUNDS {
        let callers: Vec<_> = (0..THREADS)
            .map(|_| {
                let start = start.clone();
                thread::Builder::new()
                    .stack_size(64 << 10)
                    .spawn(move || {
                        start.wait();
                        let first = unsafe { work(1000, 20_000) };
                        let second = unsafe { work(1000, 20_000) };
                        assert_eq!((first, second), (EXPECTED, EXPECTED));
                    })
                    .unwrap()
            })
            .collect();
        for caller in callers {
            caller.join().unwrap();
        }
        // Each thread's local was dropped as it ended, and once.
        assert_eq!(unsafe { dropped() }, (round + 1) * THREADS);
    }
    println!("{} concurrent callers, locals dropped {}", THREADS * ROUNDS, unsafe { dropped() });
    println!("main thread {}", unsafe { work(1000, 20_000) });

    // Buffers that one thread makes and another hands back.
    let before = peak();
    for i in 0..BUFFERS {
        let byte = i as u8;
        let at = thread::spawn(move || unsafe { make(LEN, byte) } as usize).join().unwrap() as *mut u8;
        let bytes = unsafe { std::slice::from_raw_parts(at, LEN) };
        assert!(bytes[0] == byte && bytes[LEN - 1] == byte);
        if !leak {
            unsafe { release(at, LEN) };
        }
    }
    let grown = peak() - before;
    assert!(grown < 500, "the heap grew by {grown} MiB");
    println!("{BUFFERS} buffers of 1 MiB went back to the heap");
}
