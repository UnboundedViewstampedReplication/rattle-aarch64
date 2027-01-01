// SPDX-License-Identifier: Apache-2.0

trait Source {
    type Item;

    fn item(&self) -> Self::Item;
}

trait Left: Source {}

trait Right: Source {}

trait Both: Left + Right {}

fn up(it: &dyn Both<Item = u8>) -> &dyn Right<Item = u8> {
    it
}

fn main() {}
