// SPDX-License-Identifier: Apache-2.0
use std::sync::atomic::{AtomicU32, Ordering::Relaxed};

include!(concat!(env!("OUT_DIR"), "/rattle.rs"));

static CALLS: AtomicU32 = AtomicU32::new(0);
static RECEIVED: AtomicU32 = AtomicU32::new(0);

extern "C" fn from_host(x: u32) -> u32 {
    CALLS.fetch_add(1, Relaxed);
    RECEIVED.store(x, Relaxed);
    x.wrapping_add(23) ^ 0x8000_0000
}

fn main() {
    for x in [0, 1, 19, 127, 0x8000_0001, 0x7fff_ffff, u32::MAX] {
        CALLS.store(0, Relaxed);
        // Both bindings take plain u32 values. The callback never unwinds.
        let adjusted = unsafe { rat_adjust(x) };
        let result = unsafe { rat_mix(x, from_host) };
        assert_eq!(CALLS.load(Relaxed), 1);
        let received = RECEIVED.load(Relaxed);
        println!("{x} {adjusted} {received} {result}");
    }
}
