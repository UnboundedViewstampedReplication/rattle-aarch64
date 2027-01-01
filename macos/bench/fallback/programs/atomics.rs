// SPDX-License-Identifier: Apache-2.0
// Usage: atomics SIZE SEED. Each kind of atomic update, by one thread and by two.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU8, AtomicU32, AtomicU64, AtomicUsize, Ordering};
use std::thread;

fn next(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E37_79B9_7F4A_7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

fn mix(sum: u64, value: u64) -> u64 {
    (sum ^ value).wrapping_mul(0x0000_0100_0000_01B3)
}

struct Cells {
    small: AtomicU8,
    middle: AtomicU32,
    large: AtomicU64,
    flag: AtomicBool,
    count: AtomicUsize,
}

fn alone(size: u64, seed: u64) -> u64 {
    let cells = Cells {
        small: AtomicU8::new(1),
        middle: AtomicU32::new(2),
        large: AtomicU64::new(3),
        flag: AtomicBool::new(false),
        count: AtomicUsize::new(0),
    };
    let mut state = seed;
    let mut sum = 0;
    for _ in 0..size {
        let value = next(&mut state);
        sum = mix(sum, cells.small.fetch_add(value as u8, Ordering::Relaxed) as u64);
        sum = mix(sum, cells.middle.fetch_xor(value as u32, Ordering::AcqRel) as u64);
        sum = mix(sum, cells.middle.fetch_max(value as u32 >> 8, Ordering::Acquire) as u64);
        sum = mix(sum, cells.large.fetch_and(value | 0xFFFF, Ordering::Release));
        sum = mix(sum, cells.large.fetch_or(value >> 3, Ordering::SeqCst));
        sum = mix(sum, cells.large.fetch_sub(value >> 9, Ordering::Relaxed));
        sum = mix(sum, cells.flag.swap(value & 1 == 1, Ordering::AcqRel) as u64);
        let seen = cells.large.load(Ordering::Acquire);
        let wanted = if value & 2 == 0 { seen } else { seen ^ 1 };
        match cells.large.compare_exchange(wanted, value, Ordering::SeqCst, Ordering::Relaxed) {
            Ok(old) => sum = mix(sum, old),
            Err(other) => sum = mix(sum, !other),
        }
        cells.count.store(value as usize & 0xFFFF, Ordering::Release);
        sum = mix(sum, cells.count.load(Ordering::SeqCst) as u64);
    }
    sum
}

/// Two threads add to the same cells. The totals don't depend on who comes first.
fn together(size: u64, seed: u64) -> u64 {
    fn add(cells: &Cells, size: u64, seed: u64) {
        let mut state = seed;
        for _ in 0..size {
            let value = next(&mut state) % 1000;
            cells.large.fetch_add(value, Ordering::Relaxed);
            cells.count.fetch_max(value as usize, Ordering::AcqRel);
        }
    }
    let cells = Arc::new(Cells {
        small: AtomicU8::new(0),
        middle: AtomicU32::new(0),
        large: AtomicU64::new(0),
        flag: AtomicBool::new(false),
        count: AtomicUsize::new(0),
    });
    let theirs = Arc::clone(&cells);
    let other = thread::spawn(move || add(&theirs, size, seed ^ 1));
    add(&cells, size, seed);
    other.join().unwrap();
    mix(cells.large.load(Ordering::SeqCst), cells.count.load(Ordering::SeqCst) as u64)
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    let size: u64 = arguments[1].parse().unwrap();
    let seed: u64 = arguments[2].parse().unwrap();
    println!("{} {}", alone(size, seed), together(size, seed));
}
