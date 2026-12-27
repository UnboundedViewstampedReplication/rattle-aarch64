// SPDX-License-Identifier: Apache-2.0

//! This compiles. The Mac has no answer to the system call, and the program has to say so and stop.

fn main() {
    println!("before");
    let made = std::os::linux::inotify_init1(0);
    println!("after {made}");
}
