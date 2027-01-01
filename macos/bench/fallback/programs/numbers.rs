// SPDX-License-Identifier: Apache-2.0
// Usage: numbers SIZE SEED. Integers, floating point, and numbers to text and back.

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

fn gcd(mut a: u64, mut b: u64) -> u64 {
    while b != 0 {
        (a, b) = (b, a % b);
    }
    a
}

fn power(base: u64, mut exponent: u64, modulus: u64) -> u64 {
    let (mut result, mut square) = (1u128, base as u128);
    while exponent > 0 {
        if exponent & 1 == 1 {
            result = result * square % modulus as u128;
        }
        square = square * square % modulus as u128;
        exponent >>= 1;
    }
    result as u64
}

fn integers(size: u64, seed: u64) -> u64 {
    let mut state = seed;
    let mut sum = 0;
    for i in 0..size {
        let (a, b) = (next(&mut state), next(&mut state));
        sum = mix(sum, gcd(a, b | 1));
        if i % 16 == 0 {
            sum = mix(sum, power(a % 0xFFFF_FFFF_FFC5, b % 4096, 0xFFFF_FFFF_FFC5));
        }
        sum = mix(sum, (a.count_ones() + b.leading_zeros() + a.trailing_zeros()) as u64);
        sum = mix(sum, (a as i64 >> 7).wrapping_sub(b as i64 / 1000) as u64);
    }
    sum
}

/// Three bodies that attract each other. Only adding, multiplying, dividing and square roots,
/// so every compiler gives the same bits.
fn floats(steps: u64, seed: u64) -> u64 {
    let mut state = seed;
    let mut place = [[0.0f64; 3]; 3];
    let mut speed = [[0.0f64; 3]; 3];
    let weight = [10.0f64, 1.0, 0.5];
    for (i, body) in place.iter_mut().enumerate() {
        for axis in body.iter_mut() {
            *axis = i as f64 * 4.0 + (next(&mut state) % 1000) as f64 / 1000.0;
        }
    }
    for _ in 0..steps {
        for i in 0..3 {
            for j in 0..3 {
                if i == j {
                    continue;
                }
                let mut square = 0.01;
                for axis in 0..3 {
                    let far = place[j][axis] - place[i][axis];
                    square += far * far;
                }
                let pull = weight[j] / (square * square.sqrt());
                for axis in 0..3 {
                    speed[i][axis] += (place[j][axis] - place[i][axis]) * pull * 0.001;
                }
            }
        }
        for i in 0..3 {
            for axis in 0..3 {
                place[i][axis] += speed[i][axis] * 0.001;
            }
        }
    }
    let mut sum = 0;
    for body in place {
        for axis in body {
            sum = mix(sum, axis.to_bits());
        }
    }
    sum
}

/// Writes numbers as text and reads them again.
fn text(size: u64, seed: u64) -> u64 {
    let mut state = seed;
    let mut sum = 0;
    for _ in 0..size {
        let whole = next(&mut state) >> (next(&mut state) % 64);
        let written = whole.to_string();
        sum = mix(sum, written.len() as u64);
        sum = mix(sum, written.parse::<u64>().unwrap());

        let part = (next(&mut state) % 1_000_000_007) as f64 / 1024.0;
        let shown = format!("{part:.3} {part}");
        for byte in shown.bytes() {
            sum = mix(sum, byte as u64);
        }
        let back: f64 = shown.split(' ').nth(1).unwrap().parse().unwrap();
        assert!(back == part);
    }
    sum
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    let size: u64 = arguments[1].parse().unwrap();
    let seed: u64 = arguments[2].parse().unwrap();
    println!("{} {} {}", integers(size, seed), floats(size, seed), text(size / 4, seed));
}
