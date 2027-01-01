// SPDX-License-Identifier: Apache-2.0
// The same source is compiled by rustc and Rattle's Rust dialect.
pub fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<usize>().unwrap();
    assert!(n >= 2 && n <= 50_000_000);
    let mut prime = vec![1u8; n + 1];
    let mut p = 2usize;
    while p * p <= n {
        if prime[p] != 0 {
            let mut j = p * p;
            while j <= n {
                prime[j] = 0;
                j += p;
            }
        }
        p += 1;
    }
    let mut count = 0usize;
    let mut sum = 0u64;
    for i in 2..=n {
        if prime[i] != 0 {
            count += 1;
            sum += i as u64;
        }
    }
    println!("{} {}", count, sum);
}
