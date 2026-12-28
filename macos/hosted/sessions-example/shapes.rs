// SPDX-License-Identifier: Apache-2.0
//! The dependency that `sessions.py` edits. Each text that it replaces appears once in this file.

pub const AWARD: u32 = 10;
pub static LABEL: &str = "win";

#[derive(Clone, Copy)]
pub struct Entry {
    pub tag: u8,
    pub score: u32,
}

pub fn entry(seed: u32) -> Entry {
    Entry { score: settle(seed), tag: (seed as u8 % 7).into() }
}

/// Generic, so each caller above has a copy of its own.
pub fn fold<T: Copy + Into<u64>>(items: &[T]) -> u64 {
    let mut sum = 1u64;
    for &item in items {
        sum = sum.wrapping_mul(3) ^ item.into();
    }
    sum
}

fn settle(x: u32) -> u32 {
    x.rotate_left(5) ^ 0x51
}
