// SPDX-License-Identifier: Apache-2.0
//! The standalone Rust file of the example.

pub struct Counted(u32);

impl Counted {
    pub fn new(value: u32) -> Self {
        Counted(value)
    }

    pub fn get(&self) -> u32 {
        self.0
    }
}

impl Drop for Counted {
    fn drop(&mut self) {
        println!("dropped {}", self.0);
        use std::io::Write;
        std::io::stdout().flush().unwrap();
    }
}

pub fn total(values: &[u32]) -> u32 {
    values.iter().sum()
}

pub fn length(text: &str) -> usize {
    text.len()
}

pub fn narrow(a: u8, b: bool, c: i16) -> i32 {
    i32::from(a) + i32::from(b) + i32::from(c)
}
