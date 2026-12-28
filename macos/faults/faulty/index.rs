fn pick(items: &[u8], i: usize) -> u8 {
    items[i]
}

pub fn run() -> u8 {
    let all = [1, 2, 3, 99];
    pick(&all[..3], 3)
}
