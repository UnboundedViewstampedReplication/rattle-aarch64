// SPDX-License-Identifier: Apache-2.0
fn main() {
    let seed = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    for value in left::run(seed) {
        println!("left {value}");
    }
    for value in right::run(seed) {
        println!("right {value}");
    }
}
