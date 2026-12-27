// SPDX-License-Identifier: Apache-2.0

trait Root {
    fn root(&self) -> u32;
}

trait Leaf: Root {}

fn both(it: Box<dyn Leaf>) -> u32 {
    let up: Box<dyn Root> = it;
    up.root() + it.root()
}

fn main() {}
