fn narrow(n: u32) -> u8 {
    if n < 256 { n as u8 } else { 255 }
}

pub fn run() -> u8 {
    narrow(300)
}
