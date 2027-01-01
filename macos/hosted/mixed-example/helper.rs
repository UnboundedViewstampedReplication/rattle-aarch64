// SPDX-License-Identifier: Apache-2.0
//! The dependency that both callers reuse. `mixed.py` edits a copy of it, so
//! each constant that it changes appears once in this file.

pub trait Mix {
    fn mix(&self, x: u32) -> u32;
}

#[derive(Clone, Copy)]
pub struct State {
    pub count: u16,
    pub sum: u32,
}

/// Generic, so an optimized caller can hold a copy of this body.
pub fn fold<T: Mix>(parts: &[T], seed: u32) -> State {
    let mut state = State { count: 0, sum: seed };
    for part in parts {
        state.sum = part.mix(state.sum) ^ 0x51;
        state.count += 1;
    }
    state
}

/// Its body is exported as well.
#[inline]
pub fn step(x: u32) -> u32 {
    x.rotate_left(5) ^ 0x9e37
}

/// Neither this body nor the next is exported.
pub fn plain(x: u32) -> u32 {
    secret(x).wrapping_add(11)
}

fn secret(x: u32) -> u32 {
    x.wrapping_mul(31) ^ (x >> 7)
}

/// Calls back into the caller's code.
pub fn through(part: &dyn Mix, x: u32) -> u32 {
    part.mix(x) ^ 5
}

/// The caller frees what this allocates.
pub fn trail(x: u32) -> Vec<u32> {
    let mut seen = Vec::new();
    let mut value = x;
    while seen.len() < 4 {
        value = secret(value);
        seen.push(value);
    }
    seen
}
