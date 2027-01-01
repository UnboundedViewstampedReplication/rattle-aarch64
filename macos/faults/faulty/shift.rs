fn shift(a: u8, count: u8) -> u8 {
    a << count
}

pub fn run() -> u8 {
    shift(1, 9)
}
