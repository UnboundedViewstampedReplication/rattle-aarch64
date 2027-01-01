// SPDX-License-Identifier: Apache-2.0
use kernels::{Add, Step, Turn};

fn main() {
    let seed = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    let wide = (seed as u64) << 32 | seed.wrapping_mul(0x9e37_79b9) as u64;
    let mut items = Vec::new();
    for at in 0..37u32 {
        items.push(seed.wrapping_mul(at * at + 1).rotate_left(at));
    }

    println!("signed {}", kernels::signed(seed as i32));
    println!("divide {}", kernels::divide(wide, seed as u64 >> 3));
    println!("count {}", kernels::count(seed));
    println!("branch {}", kernels::branch(seed));
    println!("switch {}", kernels::switch(seed));
    println!("repeat {}", kernels::repeat(seed));
    println!("long {}", kernels::long(wide, wide >> 5));
    println!("float {}", kernels::float(seed));
    println!("sum {}", kernels::sum(&items));
    kernels::sort(&mut items);
    println!("sort {} {} {} {}", items[0], items[18], items[36], kernels::sum(&items[..19]));
    println!("generic {} {}", kernels::generic(&Add(seed | 1), seed), kernels::generic(&Turn(seed), 5));
    let parts: Vec<Box<dyn Step>> = vec![Box::new(Add(9)), Box::new(Turn(seed)), Box::new(Add(seed))];
    println!("dynamic {}", kernels::dynamic(&parts, seed));
    println!("text {}", kernels::text(seed));
    println!("aligned {}", kernels::aligned(wide));
    println!("large {}", kernels::large(seed));
    println!("spread {}", kernels::spread(wide));
}
