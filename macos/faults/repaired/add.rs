fn add(a: u8, b: u8) -> u8 {
    if a <= 255 - b { a + b } else { 255 }
}

pub fn run() -> u8 {
    add(200, 100)
}
