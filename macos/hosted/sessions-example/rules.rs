// SPDX-License-Identifier: Apache-2.0
//! No edit touches this crate or the application, so all that changes here comes from below.

use shapes::Entry;

/// Holds the size and the fields of an `Entry`.
pub fn table(seed: u32) -> [Entry; 3] {
    [shapes::entry(seed), shapes::entry(seed ^ 1), shapes::entry(seed >> 3)]
}

pub fn width() -> usize {
    std::mem::size_of::<[Entry; 3]>()
}

pub fn total(seed: u32) -> u64 {
    let rows = table(seed);
    let tags = rows.map(|row| row.tag);
    let scores = rows.map(|row| row.score);
    shapes::fold(&tags) ^ shapes::fold(&scores)
}
