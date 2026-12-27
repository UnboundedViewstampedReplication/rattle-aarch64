// SPDX-License-Identifier: Apache-2.0
//! `mixed.py` compiles this file as two crates, `left` and `right`.

use helper::Mix;

struct Scale(u32);

impl Mix for Scale {
    fn mix(&self, x: u32) -> u32 {
        x.wrapping_mul(self.0).wrapping_add(1)
    }
}

/// What each function of the helper returned.
pub fn run(seed: u32) -> Vec<u32> {
    let parts = [Scale(3), Scale(seed | 1), Scale(7)];
    let state = helper::fold(&parts, seed);
    let stepped = helper::step(state.sum);
    let plain = helper::plain(stepped);
    let through = helper::through(&parts[1], plain);
    let mut seen = vec![state.sum, state.count as u32, stepped, plain, through];
    seen.extend(helper::trail(through));
    seen
}
