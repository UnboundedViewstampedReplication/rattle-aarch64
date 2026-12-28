pub fn run() -> u8 {
    let mut byte = 7;
    let start = {
        &raw mut byte
    };
    unsafe { *start }
}
