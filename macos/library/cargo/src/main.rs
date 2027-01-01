include!(concat!(env!("OUT_DIR"), "/rattle/host_rattle.rs"));

fn main() {
    let items = [
        Item { price: 7, count: 3, taxed: false },
        Item { price: 20, count: 1, taxed: true },
        Item { price: 500, count: 9, taxed: false },
    ];
    let sum = total(&items);
    let mut values = [1, 2, 3];
    double_all(&mut values);
    println!("Rust says {} over {} lines, limit {LIMIT}, {values:?}", sum.amount, sum.lines);
}
