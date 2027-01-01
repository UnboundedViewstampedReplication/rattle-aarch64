// SPDX-License-Identifier: Apache-2.0
// Fifteen small workloads, one source for rustc and for Rattle. Usage: work NAME SIZE SEED.
// Each prints one line that depends on its whole result.

use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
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

fn random(n: usize, seed: u64, below: u64) -> Vec<u64> {
    let mut state = seed;
    let mut values = Vec::with_capacity(n);
    for _ in 0..n {
        values.push(next(&mut state) % below);
    }
    values
}

fn loops(n: usize, seed: u64) -> u64 {
    let mut sum = seed;
    let mut i = 0u64;
    while i < n as u64 {
        sum = sum.wrapping_add((i.wrapping_mul(i) ^ (sum >> 7)).wrapping_mul(31));
        i += 1;
    }
    sum
}

fn sort_values(values: &mut [u64]) {
    // Heap sort: the same code for both compilers, and no library's choice of algorithm.
    fn sift(v: &mut [u64], mut at: usize, end: usize) {
        loop {
            let mut child = 2 * at + 1;
            if child >= end {
                return;
            }
            if child + 1 < end && v[child] < v[child + 1] {
                child += 1;
            }
            if v[at] >= v[child] {
                return;
            }
            v.swap(at, child);
            at = child;
        }
    }
    let n = values.len();
    let mut start = n / 2;
    while start > 0 {
        start -= 1;
        sift(values, start, n);
    }
    let mut end = n;
    while end > 1 {
        end -= 1;
        values.swap(0, end);
        sift(values, 0, end);
    }
}

fn sort(n: usize, seed: u64) -> u64 {
    let mut values = random(n, seed, u64::MAX);
    sort_values(&mut values);
    let mut sum = 0;
    for v in values {
        sum = mix(sum, v);
    }
    sum
}

fn maps(n: usize, seed: u64) -> u64 {
    let mut map: HashMap<u64, u64> = HashMap::new();
    for key in random(n, seed, (n as u64 / 4) + 1) {
        *map.entry(key).or_insert(0) += 1;
    }
    let mut sum = 0u64;
    for key in 0..(n as u64 / 4) + 1 {
        if let Some(count) = map.get(&key) {
            sum = mix(sum, key.wrapping_mul(31).wrapping_add(*count));
        }
    }
    sum
}

fn lookup(n: usize, seed: u64) -> u64 {
    let mut table = random(n / 8 + 1, seed, 1 << 40);
    sort_values(&mut table);
    let mut state = seed ^ 5;
    let mut sum = 0u64;
    for i in 0..n {
        let wanted = if i % 2 == 0 { table[(next(&mut state) as usize) % table.len()] } else { next(&mut state) % (1 << 40) };
        let (mut low, mut high) = (0, table.len());
        while low < high {
            let middle = low + (high - low) / 2;
            if table[middle] < wanted {
                low = middle + 1;
            } else {
                high = middle;
            }
        }
        sum = mix(sum, low as u64);
    }
    sum
}

fn parse(n: usize, seed: u64) -> u64 {
    let mut text = Vec::new();
    for v in random(n, seed, 1_000_000_000) {
        let digits = v.to_string();
        for &b in digits.as_bytes() {
            text.push(b);
        }
        text.push(b',');
    }
    let mut sum = 0u64;
    let mut number = 0u64;
    for &b in &text {
        if b == b',' {
            sum = mix(sum, number);
            number = 0;
        } else {
            number = number * 10 + (b - b'0') as u64;
        }
    }
    sum
}

fn bytes(n: usize, seed: u64) -> Vec<u8> {
    // Runs of repeated bytes, so that there is something to compress.
    let mut state = seed;
    let mut out = Vec::with_capacity(n);
    while out.len() < n {
        let r = next(&mut state);
        let byte = (r % 16) as u8 + b'a';
        let mut run = 1 + (r >> 8) % 9;
        while run > 0 && out.len() < n {
            out.push(byte);
            run -= 1;
        }
    }
    out
}

fn hash(n: usize, seed: u64) -> u64 {
    let data = bytes(n, seed);
    let mut sum = 0xcbf2_9ce4_8422_2325u64;
    for _ in 0..4 {
        for &b in &data {
            sum = mix(sum, b as u64);
        }
    }
    sum
}

fn pack(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut i = 0;
    while i < data.len() {
        let mut run = 1;
        while run < 255 && i + run < data.len() && data[i + run] == data[i] {
            run += 1;
        }
        out.push(run as u8);
        out.push(data[i]);
        i += run;
    }
    out
}

fn unpack(packed: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut i = 0;
    while i + 1 < packed.len() {
        for _ in 0..packed[i] {
            out.push(packed[i + 1]);
        }
        i += 2;
    }
    out
}

fn summed(data: &[u8]) -> u64 {
    let mut sum = 0;
    for &b in data {
        sum = mix(sum, b as u64);
    }
    sum
}

fn compress(n: usize, seed: u64) -> u64 {
    summed(&pack(&bytes(n, seed)))
}

fn decompress(n: usize, seed: u64) -> u64 {
    let packed = pack(&bytes(n, seed));
    let mut sum = 0;
    for _ in 0..4 {
        sum = mix(sum, summed(&unpack(&packed)));
    }
    sum
}

fn tree(n: usize, seed: u64) -> u64 {
    let mut map = BTreeMap::new();
    for (i, key) in random(n, seed, 1 << 30).into_iter().enumerate() {
        map.insert(key, i as u64);
        if i % 3 == 0 {
            map.remove(&(key / 2));
        }
    }
    let mut sum = 0;
    for (key, value) in &map {
        sum = mix(sum, key.wrapping_add(*value));
    }
    sum
}

fn queue(n: usize, seed: u64) -> u64 {
    let (send, receive) = mpsc::sync_channel::<u64>(1024);
    let producer = thread::spawn(move || {
        let mut state = seed;
        for _ in 0..n {
            send.send(next(&mut state)).unwrap();
        }
    });
    let mut sum = 0;
    while let Ok(value) = receive.recv() {
        sum = mix(sum, value);
    }
    producer.join().unwrap();
    sum
}

fn files(n: usize, seed: u64) -> u64 {
    let data = bytes(65536, seed);
    let mut sum = 0;
    for i in 0..n {
        let name = if i % 2 == 0 { "work-a" } else { "work-b" };
        fs::write(name, &data).unwrap();
        sum = mix(sum, summed(&fs::read(name).unwrap()));
    }
    fs::remove_file("work-a").unwrap();
    fs::remove_file("work-b").unwrap();
    sum
}

fn sieve(n: usize, seed: u64) -> u64 {
    let mut composite = vec![0u8; n + 1];
    let mut p = 2;
    while p * p <= n {
        if composite[p] == 0 {
            let mut at = p * p;
            while at <= n {
                composite[at] = 1;
                at += p;
            }
        }
        p += 1;
    }
    let mut sum = seed;
    for i in 2..=n {
        if composite[i] == 0 {
            sum = mix(sum, i as u64);
        }
    }
    sum
}

fn atomics(n: usize, seed: u64) -> u64 {
    static TOTAL: AtomicU64 = AtomicU64::new(0);
    static MOST: AtomicU64 = AtomicU64::new(0);
    fn add(n: usize, seed: u64) {
        let mut state = seed;
        for _ in 0..n {
            let value = next(&mut state) % 1000;
            TOTAL.fetch_add(value, Ordering::Relaxed);
            MOST.fetch_max(value, Ordering::AcqRel);
        }
    }
    let other = thread::spawn(move || add(n, seed ^ 1));
    add(n, seed);
    other.join().unwrap();
    mix(TOTAL.load(Ordering::SeqCst), MOST.load(Ordering::SeqCst))
}

fn histogram(n: usize, seed: u64) -> u64 {
    let mut counts = [0u64; 256];
    let mut state = seed;
    for i in 0..n {
        let r = next(&mut state);
        // Every second key comes from eight values, the rest from all of them.
        let key = if i % 2 == 0 { r % 8 } else { r % 256 };
        counts[key as usize] += 1;
    }
    let mut sum = 0;
    for c in counts {
        sum = mix(sum, c);
    }
    sum
}

fn floats(n: usize, seed: u64) -> u64 {
    let mut state = seed;
    let mut values = Vec::with_capacity(n);
    for _ in 0..n {
        // Whole numbers, so that the sum is exact and any order of adding gives it.
        values.push((next(&mut state) % 1000) as f64);
    }
    let mut sum = 0.0f64;
    let mut squares = 0.0f64;
    for &v in &values {
        sum += v;
        squares += v * v;
    }
    mix(sum.to_bits(), squares.to_bits())
}

// The input generation of three workloads alone, to take its cost off theirs.
fn generate_sort(n: usize, seed: u64) -> u64 {
    random(n, seed, u64::MAX)[n / 2]
}

fn generate_histogram(n: usize, seed: u64) -> u64 {
    let mut state = seed;
    let mut sum = 0u64;
    for _ in 0..n {
        sum = sum.wrapping_add(next(&mut state));
    }
    sum
}

fn generate_floats(n: usize, seed: u64) -> u64 {
    let mut state = seed;
    let mut values = Vec::with_capacity(n);
    for _ in 0..n {
        values.push((next(&mut state) % 1000) as f64);
    }
    values[n / 2].to_bits()
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    let n: usize = arguments[2].parse().unwrap();
    let seed: u64 = arguments[3].parse().unwrap();
    let result = match arguments[1].as_str() {
        "loops" => loops(n, seed),
        "sort" => sort(n, seed),
        "maps" => maps(n, seed),
        "lookup" => lookup(n, seed),
        "parse" => parse(n, seed),
        "hash" => hash(n, seed),
        "tree" => tree(n, seed),
        "queue" => queue(n, seed),
        "files" => files(n, seed),
        "sieve" => sieve(n, seed),
        "compress" => compress(n, seed),
        "decompress" => decompress(n, seed),
        "atomics" => atomics(n, seed),
        "histogram" => histogram(n, seed),
        "floats" => floats(n, seed),
        "generate-sort" => generate_sort(n, seed),
        "generate-histogram" => generate_histogram(n, seed),
        "generate-floats" => generate_floats(n, seed),
        _ => 0,
    };
    println!("{result}");
}
