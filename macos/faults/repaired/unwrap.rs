fn half(n: u8) -> Option<u8> {
    if n % 2 == 0 { Some(n / 2) } else { None }
}

pub fn run() -> u8 {
    half(7).unwrap_or(255)
}
