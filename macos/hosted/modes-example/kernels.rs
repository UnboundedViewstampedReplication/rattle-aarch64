// SPDX-License-Identifier: Apache-2.0
//! The functions that `modes.py` compares in every mode. None is inlined, so that each has its own
//! code in every executable. Quick leaves `large` to the baseline generator, and O3 leaves `many` and
//! `spread`.

pub trait Step {
    fn step(&self, x: u32) -> u32;
}

pub struct Add(pub u32);

pub struct Turn(pub u32);

impl Step for Add {
    fn step(&self, x: u32) -> u32 {
        x.wrapping_add(self.0)
    }
}

impl Step for Turn {
    fn step(&self, x: u32) -> u32 {
        x.rotate_left(self.0 & 31) ^ 0x9e37_79b9
    }
}

#[inline(never)]
pub fn signed(x: i32) -> i32 {
    let half = x >> 1;
    let rest = x.wrapping_rem(1000);
    if x < 0 { half.wrapping_sub(rest) } else { half.wrapping_mul(rest) }
}

#[inline(never)]
pub fn divide(a: u64, b: u64) -> u64 {
    let b = b | 1;
    (a / b).wrapping_mul(3) ^ (a % b)
}

#[inline(never)]
pub fn count(x: u32) -> u32 {
    x.count_ones() + (x.leading_zeros() << 8) + (x.trailing_zeros() << 16) ^ x.swap_bytes()
}

#[inline(never)]
pub fn branch(x: u32) -> u32 {
    if x % 3 == 0 {
        if x > 1 << 31 { x - 7 } else { x + 7 }
    } else if x % 5 == 0 {
        x / 5
    } else {
        !x
    }
}

#[inline(never)]
pub fn switch(x: u32) -> u32 {
    match x % 9 {
        0 => 11,
        1 => x ^ 1,
        2 => 1013,
        3 => x >> 3,
        4 => 100_003,
        5 => x | 5,
        6 => 7,
        7 => x & 0xffff,
        _ => 0,
    }
}

/// How many steps the Collatz sequence takes, up to a limit.
#[inline(never)]
pub fn repeat(x: u32) -> u32 {
    let (mut value, mut steps) = (x as u64 + 1, 0);
    while value != 1 && steps < 500 {
        value = if value % 2 == 0 { value / 2 } else { value * 3 + 1 };
        steps += 1;
    }
    steps
}

#[inline(never)]
pub fn long(a: u64, b: u64) -> u64 {
    let product = a as u128 * b as u128;
    let sum = product.wrapping_add((a as u128) << 64) / 1_000_003;
    (sum >> 64) as u64 ^ sum as u64
}

#[inline(never)]
pub fn float(x: u32) -> u64 {
    let x = x as f64;
    let y = (x * 0.375 + 1.5) / (x + 3.0) - x * 1e-9;
    if y > 0.25 { y.to_bits() } else { (y * -2.0).to_bits() }
}

/// O3 can use vectors here.
#[inline(never)]
pub fn sum(items: &[u32]) -> u32 {
    let mut total = 0u32;
    for &item in items {
        total = total.wrapping_add(item ^ 0x55);
    }
    total
}

#[inline(never)]
pub fn sort(items: &mut [u32]) {
    for end in 1..items.len() {
        let mut at = end;
        while at > 0 && items[at - 1] > items[at] {
            items.swap(at - 1, at);
            at -= 1;
        }
    }
}

#[inline(never)]
pub fn generic<T: Step>(part: &T, x: u32) -> u32 {
    let mut value = x;
    for _ in 0..3 {
        value = part.step(value);
    }
    value
}

#[inline(never)]
pub fn dynamic(parts: &[Box<dyn Step>], x: u32) -> u32 {
    let mut value = x;
    for part in parts {
        value = part.step(value);
    }
    value
}

#[inline(never)]
pub fn text(x: u32) -> String {
    let mut out = String::new();
    for part in 0..3 {
        out.push_str(&format!("{:x}.", x.rotate_right(part * 7)));
    }
    out
}

#[repr(align(64))]
struct Line([u64; 8]);

/// Its storage is aligned to more than the stack is.
#[inline(never)]
pub fn aligned(x: u64) -> u64 {
    let mut line = Line([x; 8]);
    fill(&mut line);
    let mut total = (&raw const line).addr() as u64 % 64;
    for value in line.0 {
        total = total.rotate_left(9) ^ value;
    }
    total
}

#[inline(never)]
fn fill(line: &mut Line) {
    for at in 0..8 {
        line.0[at] = line.0[at].wrapping_mul(at as u64 + 3);
    }
}

const LARGE: usize = (1 << 20) + 4096;

/// It has a value of more than 1 MiB.
#[inline(never)]
pub fn large(x: u32) -> u32 {
    let mut bytes = [x as u8; LARGE];
    let mut at = x as usize % LARGE;
    for turn in 0..64 {
        bytes[at] = bytes[at].wrapping_add(turn);
        at = (at * 5 + 4097) % LARGE;
    }
    let mut total = 0u32;
    for &byte in &bytes {
        total = total.rotate_left(3) ^ byte as u32;
    }
    total
}

macro_rules! many {
    ($($name:ident)*) => {
        /// It takes 260 numbers.
        #[inline(never)]
        pub fn many($($name: u64),*) -> u64 {
            let mut total = 0u64;
            $(total = total.rotate_left(7) ^ $name;)*
            total
        }

        /// It passes 260 numbers.
        #[inline(never)]
        pub fn spread(x: u64) -> u64 {
            let mut next = x;
            $(
                next = next.wrapping_mul(0x5851_f42d_4c95_7f2d).wrapping_add(1);
                let $name = next;
            )*
            many($($name),*)
        }
    };
}

many! {
    a0 a1 a2 a3 a4 a5 a6 a7 a8 a9 a10 a11 a12 a13 a14 a15 a16 a17 a18 a19 a20 a21 a22 a23 a24 a25
    a26 a27 a28 a29 a30 a31 a32 a33 a34 a35 a36 a37 a38 a39 a40 a41 a42 a43 a44 a45 a46 a47 a48 a49
    a50 a51 a52 a53 a54 a55 a56 a57 a58 a59 a60 a61 a62 a63 a64 a65 a66 a67 a68 a69 a70 a71 a72 a73
    a74 a75 a76 a77 a78 a79 a80 a81 a82 a83 a84 a85 a86 a87 a88 a89 a90 a91 a92 a93 a94 a95 a96 a97
    a98 a99 a100 a101 a102 a103 a104 a105 a106 a107 a108 a109 a110 a111 a112 a113 a114 a115 a116
    a117 a118 a119 a120 a121 a122 a123 a124 a125 a126 a127 a128 a129 a130 a131 a132 a133 a134 a135
    a136 a137 a138 a139 a140 a141 a142 a143 a144 a145 a146 a147 a148 a149 a150 a151 a152 a153 a154
    a155 a156 a157 a158 a159 a160 a161 a162 a163 a164 a165 a166 a167 a168 a169 a170 a171 a172 a173
    a174 a175 a176 a177 a178 a179 a180 a181 a182 a183 a184 a185 a186 a187 a188 a189 a190 a191 a192
    a193 a194 a195 a196 a197 a198 a199 a200 a201 a202 a203 a204 a205 a206 a207 a208 a209 a210 a211
    a212 a213 a214 a215 a216 a217 a218 a219 a220 a221 a222 a223 a224 a225 a226 a227 a228 a229 a230
    a231 a232 a233 a234 a235 a236 a237 a238 a239 a240 a241 a242 a243 a244 a245 a246 a247 a248 a249
    a250 a251 a252 a253 a254 a255 a256 a257 a258 a259
}
