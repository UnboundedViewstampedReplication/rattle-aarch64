// SPDX-License-Identifier: Apache-2.0
//! The offline Cargo dependency of the example.

pub fn volume() -> u32 {
    if cfg!(feature = "loud") { 11 } else { 3 }
}
