// SPDX-License-Identifier: Apache-2.0

trait Root {}

fn size(it: &dyn Root) -> usize {
    size_of_val(it)
}

fn main() {}
