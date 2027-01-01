fn pick(items: &[u8], i: usize) -> u8 {
    if i < items.len() { items[i] } else { 255 }
}

pub fn run() -> u8 {
    let all = [1, 2, 3, 99];
    pick(&all[..3], 3)
}
