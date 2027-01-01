// SPDX-License-Identifier: Apache-2.0
// Sorting, histograms and floating point on inputs made from a seed that is read when the program
// runs, one source for rustc and for Rattle. Usage: inputs WORK KIND SIZE SEED TIMES REPEATS.
// Each repeat makes the input, does the work TIMES times and prints a line that depends on the
// whole result, the nanoseconds of making the input and those of the work. The clock of some
// programs counts whole microseconds on a Mac, so TIMES has to be large where SIZE is small.

use std::hint::black_box;
use std::time::Instant;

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

fn unit(state: &mut u64) -> f64 {
    (next(state) >> 11) as f64 / 9007199254740992.0
}

fn keys(kind: &str, n: usize, seed: u64) -> Vec<u64> {
    let mut state = seed;
    let mut keys = Vec::with_capacity(n);
    if kind == "random" {
        for _ in 0..n {
            keys.push(next(&mut state));
        }
    } else if kind == "few" {
        // Sixteen values in all.
        for _ in 0..n {
            keys.push((next(&mut state) % 16).wrapping_mul(0x0123_4567_89AB_CDEF));
        }
    } else {
        let mut key = 0;
        for _ in 0..n {
            key += 1 + next(&mut state) % 1000;
            keys.push(key);
        }
        if kind == "falling" {
            for i in 0..n / 2 {
                keys.swap(i, n - 1 - i);
            }
        } else if kind == "nearly" {
            // Rising, but for one swap of two places for every hundred keys.
            for _ in 0..n / 100 {
                let a = next(&mut state) as usize % n;
                let b = next(&mut state) as usize % n;
                keys.swap(a, b);
            }
        } else {
            assert!(kind == "rising");
        }
    }
    keys
}

fn heap_sort(values: &mut [u64]) {
    // As in ../workloads/work.rs: the same code for every compiler, and no library's algorithm.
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

fn buckets(kind: &str, n: usize, seed: u64, table: u64) -> Vec<u64> {
    let mut state = seed;
    let mut keys = Vec::with_capacity(n);
    let mut key = 0;
    for i in 0..n {
        if kind == "even" {
            key = next(&mut state) % table;
        } else if kind == "skewed" {
            // Every second key comes from eight values, the rest from all of them.
            let r = next(&mut state);
            key = if i % 2 == 0 { r % 8 } else { r % table };
        } else {
            // Runs of 64 equal keys.
            assert!(kind == "runs");
            if i % 64 == 0 {
                key = next(&mut state) % table;
            }
        }
        keys.push(key);
    }
    keys
}

fn count(keys: &[u64], counts: &mut [u64]) {
    for &key in keys {
        counts[key as usize] += 1;
    }
}

fn floats(kind: &str, n: usize, seed: u64) -> Vec<f64> {
    let mut state = seed;
    let mut values = Vec::with_capacity(n);
    for _ in 0..n {
        let r = next(&mut state);
        values.push(if kind == "whole" {
            // Whole numbers below 1000, so that both sums are exact.
            (r % 1000) as f64
        } else if kind == "wide" {
            // Either sign and 41 powers of two, so that every addition rounds.
            let exponent = 1003 + (r >> 53) % 41;
            f64::from_bits((r & 0x800F_FFFF_FFFF_FFFF) | (exponent << 52))
        } else {
            // Subnormal numbers, whose squares are zero.
            assert!(kind == "tiny");
            f64::from_bits(r >> 12)
        });
    }
    values
}

fn sums(values: &[f64], before: (f64, f64)) -> (f64, f64) {
    let (mut sum, mut squares) = before;
    for &v in values {
        sum += v;
        squares += v * v;
    }
    (sum, squares)
}

fn units(n: usize, seed: u64) -> Vec<f64> {
    let mut state = seed;
    let mut values = Vec::with_capacity(n);
    for _ in 0..n {
        values.push(unit(&mut state));
    }
    values
}

fn multiply(a: &[f64], b: &[f64], c: &mut [f64], n: usize) {
    for i in 0..n {
        for k in 0..n {
            let factor = a[i * n + k];
            for j in 0..n {
                c[i * n + j] += factor * b[k * n + j];
            }
        }
    }
}

#[derive(Clone, Copy)]
struct Body {
    x: f64,
    y: f64,
    z: f64,
    vx: f64,
    vy: f64,
    vz: f64,
    mass: f64,
}

fn bodies(n: usize, seed: u64) -> Vec<Body> {
    let mut state = seed;
    let mut bodies = Vec::with_capacity(n);
    for _ in 0..n {
        let x = unit(&mut state);
        let y = unit(&mut state);
        let z = unit(&mut state);
        let mass = unit(&mut state) / n as f64;
        bodies.push(Body { x, y, z, vx: 0.0, vy: 0.0, vz: 0.0, mass });
    }
    bodies
}

fn attract(bodies: &mut [Body], steps: usize) {
    let n = bodies.len();
    for _ in 0..steps {
        for i in 0..n {
            for j in i + 1..n {
                let dx = bodies[i].x - bodies[j].x;
                let dy = bodies[i].y - bodies[j].y;
                let dz = bodies[i].z - bodies[j].z;
                let square = dx * dx + dy * dy + dz * dz + 0.01;
                let pull = 0.001 / (square * square.sqrt());
                let (here, there) = (bodies[i].mass * pull, bodies[j].mass * pull);
                bodies[i].vx -= dx * there;
                bodies[i].vy -= dy * there;
                bodies[i].vz -= dz * there;
                bodies[j].vx += dx * here;
                bodies[j].vy += dy * here;
                bodies[j].vz += dz * here;
            }
        }
        for i in 0..n {
            bodies[i].x += 0.001 * bodies[i].vx;
            bodies[i].y += 0.001 * bodies[i].vy;
            bodies[i].z += 0.001 * bodies[i].vz;
        }
    }
}

/// Memory that has been written, so that the work doesn't pay for its first use.
fn zeros(n: usize) -> Vec<u64> {
    let mut values = Vec::with_capacity(n);
    for _ in 0..n {
        values.push(0);
    }
    black_box(values)
}

fn nanoseconds(since: Instant) -> u64 {
    since.elapsed().as_nanos() as u64
}

/// The result, and the nanoseconds of making the input and of the work.
fn once(work: &str, kind: &str, n: usize, seed: u64, times: usize) -> (u64, u64, u64) {
    let mut sum = 0;
    let (made, worked);
    if work == "heap" || work == "library" {
        // Sorting changes its input, so each time needs its own.
        let start = Instant::now();
        let mut inputs = Vec::with_capacity(times);
        for _ in 0..times {
            inputs.push(keys(kind, n, seed));
        }
        let mut inputs = black_box(inputs);
        made = nanoseconds(start);
        let start = Instant::now();
        for values in inputs.iter_mut() {
            if work == "heap" {
                heap_sort(values);
            } else {
                values.sort_unstable();
            }
        }
        let inputs = black_box(inputs);
        worked = nanoseconds(start);
        for values in inputs {
            for v in values {
                sum = mix(sum, v);
            }
        }
    } else if work == "small" || work == "large" {
        let table = if work == "small" { 256 } else { 1 << 20 };
        let mut counts = zeros(table);
        let start = Instant::now();
        let keys = black_box(buckets(kind, n, seed, table as u64));
        made = nanoseconds(start);
        let start = Instant::now();
        for _ in 0..times {
            count(&keys, &mut counts);
        }
        let counts = black_box(counts);
        worked = nanoseconds(start);
        for c in counts {
            sum = mix(sum, c);
        }
    } else if work == "sum" {
        let start = Instant::now();
        let values = black_box(floats(kind, n, seed));
        made = nanoseconds(start);
        let start = Instant::now();
        let mut both = (0.0, 0.0);
        for _ in 0..times {
            both = sums(&values, both);
        }
        let (total, squares) = black_box(both);
        worked = nanoseconds(start);
        sum = mix(total.to_bits(), squares.to_bits());
    } else if work == "matrix" {
        assert!(kind == "unit");
        let mut c: Vec<f64> = Vec::with_capacity(n * n);
        for _ in 0..n * n {
            c.push(0.0);
        }
        let start = Instant::now();
        let a = black_box(units(n * n, seed));
        let b = black_box(units(n * n, seed ^ 1));
        made = nanoseconds(start);
        let start = Instant::now();
        for _ in 0..times {
            multiply(&a, &b, &mut c, n);
        }
        let c = black_box(c);
        worked = nanoseconds(start);
        for v in c {
            sum = mix(sum, v.to_bits());
        }
    } else {
        assert!(work == "bodies" && kind == "unit");
        let start = Instant::now();
        let mut found = black_box(bodies(n, seed));
        made = nanoseconds(start);
        let start = Instant::now();
        attract(&mut found, times);
        let found = black_box(found);
        worked = nanoseconds(start);
        for body in found {
            sum = mix(mix(mix(sum, body.x.to_bits()), body.y.to_bits()), body.z.to_bits());
        }
    }
    (sum, made, worked)
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    let n: usize = arguments[3].parse().unwrap();
    let seed: u64 = arguments[4].parse().unwrap();
    let times: usize = arguments[5].parse().unwrap();
    let repeats: usize = arguments[6].parse().unwrap();
    for _ in 0..repeats {
        let (sum, made, worked) = once(&arguments[1], &arguments[2], n, seed, times);
        println!("{sum} {made} {worked}");
    }
}
