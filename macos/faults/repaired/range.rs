fn prefix(items: &[u8], count: usize) -> &[u8] {
    if count <= items.len() { &items[..count] } else { items }
}

pub fn run() -> u8 {
    let all = [1, 2, 3, 99];
    let part = prefix(&all[..3], 4);
    if part.len() > 3 { part[3] } else { 255 }
}
