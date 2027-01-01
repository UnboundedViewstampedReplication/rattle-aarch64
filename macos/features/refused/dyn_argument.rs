// SPDX-License-Identifier: Apache-2.0

trait Root {
    fn root(&self) -> u32;
}

fn twice<T: Root + ?Sized>(it: &T) -> u32 {
    it.root() * 2
}

fn through(it: &dyn Root) -> u32 {
    twice(it)
}

fn main() {}
