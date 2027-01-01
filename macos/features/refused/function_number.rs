// SPDX-License-Identifier: Apache-2.0

fn one() -> u32 { 1 }

fn main() {
    println!("{}", one as usize != 0);
}
