fn shift(a: u8, count: u8) -> u8 {
    if count < 8 { a << count } else { 255 }
}

pub fn run() -> u8 {
    shift(1, 9)
}
