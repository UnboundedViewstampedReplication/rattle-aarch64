// SPDX-License-Identifier: Apache-2.0
// collisions.py adds the module `names`, with one export for each name that
// the Mac runtime imports, and `call_all`, which adds up what they return.
use std::io::Write;

#[unsafe(no_mangle)]
pub extern "C" fn unrelated(value: u32) -> u32 {
    value.wrapping_mul(3) ^ 9
}

fn main() {
    // The runtime answers these through its imports of the same names.
    let path = std::env::args().nth(1).expect("a file");
    std::fs::write(&path, "written").expect("write");
    let text = std::fs::read_to_string(&path).expect("read");
    std::fs::remove_file(&path).expect("remove");
    let sum = std::thread::spawn(|| (0..1000u64).sum::<u64>()).join().expect("thread");
    let own = names::call_all();
    let mut out = std::io::stdout().lock();
    writeln!(out, "{} {text} {sum} {own} {}", std::process::id(), unrelated(11)).expect("print");
}
