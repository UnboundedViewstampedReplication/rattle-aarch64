// SPDX-License-Identifier: Apache-2.0

//! Frames of every size: larger than a page, larger than an instruction's offset, aligned more than the stack is, and
//! thousands deep, on the main thread and on others.

use std::hint::black_box;
use std::thread;

/// A frame of `SIZE` words, all of them written and then read after a call.
#[inline(never)]
fn frame<const SIZE: usize>(n: u64) -> u64 {
    let mut words = [n; SIZE];
    for (place, it) in words.iter_mut().enumerate() {
        *it = it.wrapping_mul(place as u64 | 1);
    }
    let other = middle(&mut words, n as usize % SIZE);
    words.iter().fold(other, |sum, it| sum.rotate_left(1) ^ *it)
}

#[inline(never)]
fn middle(words: &mut [u64], place: usize) -> u64 {
    let last = words.len() - 1;
    words.swap(place, last);
    words[last / 2] += 1;
    words[place]
}

macro_rules! aligned {
    ($($name:ident $size:literal)*) => {$(
        #[repr(align($size))]
        struct $name([u8; 3]);

        impl $name {
            /// Between two unaligned variables, below a frame of any size.
            #[inline(never)]
            fn place(n: u8) -> (usize, u8) {
                let (before, mut it, after) = (black_box([n; 5]), $name([n; 3]), black_box([n; 9]));
                let at = black_box(&mut it) as *mut $name as usize;
                it.0[1] = it.0[1].wrapping_add(before[4] ^ after[8]);
                (at % $size, black_box(&it).0[1])
            }
        }
    )*};
}

aligned!(Sixteen 16 Line 64 Pair 128 Block 1024);

/// Its frames hold values that each return has to find again.
#[inline(never)]
fn deep(left: u32, value: u64) -> u64 {
    let kept = [value, value ^ left as u64, !value];
    if left == 0 {
        return black_box(kept)[1];
    }
    let below = deep(left - 1, value.wrapping_mul(31).wrapping_add(1));
    below.wrapping_add(black_box(&kept)[left as usize % 3])
}

/// Two functions with frames of different sizes that call each other, by a function pointer and by name.
#[inline(never)]
fn narrow(left: u32, by: fn(u32, u64) -> u64) -> u64 {
    if left == 0 { 1 } else { by(left - 1, left as u64).wrapping_mul(3) }
}

#[inline(never)]
fn broad(left: u32, value: u64) -> u64 {
    let kept = black_box([value; 70]);
    narrow(left, broad).wrapping_add(kept[left as usize % 70])
}

/// A large value goes in and out by memory, and each call has its own copy.
#[derive(Clone, Copy)]
struct Large([u32; 300]);

#[inline(never)]
fn changed(mut it: Large, place: usize) -> Large {
    it.0[place] += 1;
    if place % 100 != 0 { it = changed(it, place - 1); }
    it.0[place] *= 2;
    it
}

/// A size that only the caller's type gives, with a closure that borrows from the frame.
#[inline(never)]
fn with_room<T: Copy, R>(it: T, use_it: impl FnOnce(&mut [T; 200]) -> R) -> R {
    let mut room = [it; 200];
    use_it(&mut room)
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    let word = n as u64 + 3;
    println!("{:x} {:x} {:x}", frame::<1>(word), frame::<31>(word), frame::<63>(word));
    // Around 4 KiB, 16 KiB (a page here), 32 KiB (the reach of a load's offset), and 1 MiB.
    println!("{:x} {:x} {:x}", frame::<511>(word), frame::<513>(word), frame::<2047>(word));
    println!("{:x} {:x} {:x}", frame::<2050>(word), frame::<4097>(word), frame::<131072>(word));
    println!("{:?} {:?} {:?} {:?}", Sixteen::place(n as u8), Line::place(n as u8), Pair::place(n as u8), Block::place(n as u8));
    println!("{:x} {:x}", deep(10_000 + n, word), broad(1000 + n, word));

    let large = Large([n; 300]);
    let new = changed(large, 299);
    println!("{} {} {}", large.0.iter().sum::<u32>(), new.0.iter().sum::<u32>(), new.0[250]);
    println!("{}", with_room((n as u8, 1.5f64), |room| { room[7].1 = 4.0; room.iter().map(|it| it.1).sum::<f64>() }));

    // Each thread has a stack of its own, of the size that it asked for.
    let threads: Vec<_> = [1 << 20, 4 << 20, 32 << 20].into_iter().enumerate().map(|(place, size)| {
        let depth = [500, 5000, 40_000][place];
        let started = thread::Builder::new().stack_size(size).spawn(move || (deep(depth + n, word), Block::place(place as u8)));
        started.unwrap()
    }).collect();
    for it in threads {
        println!("{:x?}", it.join().unwrap());
    }
}
