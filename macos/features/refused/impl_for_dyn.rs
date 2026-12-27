// SPDX-License-Identifier: Apache-2.0

trait Root {
    fn root(&self) -> u32;
}

trait Doubled {
    fn doubled(&self) -> u32;
}

impl Doubled for dyn Root {
    fn doubled(&self) -> u32 { self.root() * 2 }
}

fn main() {}
