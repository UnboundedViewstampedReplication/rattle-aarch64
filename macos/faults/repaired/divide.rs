fn divide(a: u8, b: u8) -> u8 {
    if b != 0 { a / b } else { 255 }
}

pub fn run() -> u8 {
    divide(7, 0)
}
