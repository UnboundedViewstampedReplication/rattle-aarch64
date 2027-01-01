pub fn run() -> u8 {
    let mut items = [1, 2, 3];
    let first = &items[0];
    let kept = *first;
    items[0] = 99;
    kept
}
