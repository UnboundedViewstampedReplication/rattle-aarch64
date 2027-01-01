// SPDX-License-Identifier: Apache-2.0

trait Tagged<T> {
    fn tagged(&self, value: T) -> u32;
}

trait Both: Tagged<u8> + Tagged<u16> {}

fn through(it: &dyn Both) -> u32 {
    it.tagged(1u8)
}

fn main() {}
