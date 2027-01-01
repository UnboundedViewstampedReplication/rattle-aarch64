// SPDX-License-Identifier: Apache-2.0
use std::sync::atomic::{AtomicUsize, Ordering};

static DROPS: AtomicUsize = AtomicUsize::new(0);

pub struct Buffer(Vec<u8>);

pub fn make(label: &str, bytes: &[u8]) -> Buffer {
    let mut owned = label.as_bytes().to_vec();
    owned.extend_from_slice(bytes);
    Buffer(owned)
}

pub fn size(buffer: &Buffer) -> usize {
    buffer.0.len()
}

pub fn read(buffer: &Buffer, at: usize) -> u8 {
    buffer.0[at]
}

impl Drop for Buffer {
    fn drop(&mut self) {
        DROPS.fetch_add(1, Ordering::SeqCst);
    }
}

pub fn drops() -> usize {
    DROPS.load(Ordering::SeqCst)
}
