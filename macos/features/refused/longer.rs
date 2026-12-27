// SPDX-License-Identifier: Apache-2.0

trait Root {}

trait Leaf: Root {}

fn longer<'a>(it: &'a dyn Leaf) -> &'static dyn Root { it }

fn held<'a>(it: Box<dyn Leaf + 'a>) -> Box<dyn Root> { it }

fn main() {}
