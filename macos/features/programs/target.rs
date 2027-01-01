// SPDX-License-Identifier: Apache-2.0

//! What a `.rs` file can learn of its target. A Mac program is compiled for ARM64 Linux and its system calls are
//! answered on the Mac, so all of this says Linux. rustc's answers differ, and `features.py` has the expected ones.

#[cfg(target_arch = "aarch64")]
const ARCH: &str = "aarch64";
#[cfg(not(target_arch = "aarch64"))]
const ARCH: &str = "another";

#[cfg(target_os = "linux")]
mod system {
    pub fn name() -> &'static str { "linux" }
}
#[cfg(target_os = "macos")]
mod system {
    pub fn name() -> &'static str { "macos" }
}

fn vendor(#[cfg(target_vendor = "apple")] _unused: u8) -> &'static str {
    if cfg!(target_vendor = "unknown") { "unknown" } else { "apple" }
}

fn main() {
    let n = std::env::args().nth(1).unwrap().parse::<u32>().unwrap();
    println!("{ARCH} {} {} {n}", system::name(), vendor(#[cfg(target_vendor = "apple")] 1));
    println!("{} {}", std::env::consts::ARCH, std::env::consts::OS);
    println!("unix {} windows {} little {}", cfg!(unix), cfg!(windows), cfg!(target_endian = "little"));
    println!("pointer {} {}", cfg!(target_pointer_width = "64"), size_of::<usize>() * 8);
    println!("atomics {} {}", cfg!(target_has_atomic = "64"), cfg!(target_has_atomic = "128"));
    // The bytes agree with what `cfg` says of their order.
    println!("bytes {}", (n + 0x0102_0304).to_ne_bytes() == (n + 0x0102_0304).to_le_bytes());
}
