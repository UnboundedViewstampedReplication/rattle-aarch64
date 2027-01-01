// SPDX-License-Identifier: Apache-2.0

trait Root {}

trait Left: Root {}

trait Right: Root {}

fn down(it: &dyn Root) -> &dyn Left { it }

fn across(it: Box<dyn Left>) -> Box<dyn Right> { it }

fn adds(it: Box<dyn Left>) -> Box<dyn Root + Send> { it }

fn main() {}
