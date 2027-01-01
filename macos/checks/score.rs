// SPDX-License-Identifier: Apache-2.0
// Common Rust 2024 subset. The same bytes go to both compilers.
fn weighted_score(values: &[u32]) -> u32 {
    let mut total = 0u32;
    let mut weight = 1u32;
    for &value in values {
        total = total.wrapping_add(value.wrapping_mul(weight));
        weight += 1;
    }
    total
}

fn main() {
    let seed = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    let values = [seed, 21, 34, 55];
    println!("{}", weighted_score(&values));
}
