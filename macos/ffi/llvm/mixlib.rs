// SPDX-License-Identifier: Apache-2.0
pub fn twist(x: u32) -> u32 {
    x.rotate_left(5).wrapping_add(7)
}
