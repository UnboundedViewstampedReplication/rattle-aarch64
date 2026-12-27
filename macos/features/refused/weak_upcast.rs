// SPDX-License-Identifier: Apache-2.0

use std::rc::Weak;

trait Root {}

trait Leaf: Root {}

fn up(it: Weak<dyn Leaf>) -> Weak<dyn Root> {
    it
}

fn main() {}
