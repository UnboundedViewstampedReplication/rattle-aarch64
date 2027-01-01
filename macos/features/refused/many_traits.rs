// SPDX-License-Identifier: Apache-2.0

macro_rules! traits {
    ($($name:ident)*) => {
        $(trait $name {
            fn run(&self) -> u32;
        })*

        trait Sixteen: $($name +)* {}
    };
}

traits!(A B C D E F G H I J K L M N O);

fn last(it: &dyn Sixteen) -> u32 {
    let up: &dyn O = it;
    up.run()
}

fn main() {}
