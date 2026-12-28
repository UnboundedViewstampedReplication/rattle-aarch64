// SPDX-License-Identifier: Apache-2.0
//! Without an argument, answers each line until its input ends, so it can outlive a build.
//! With one, does one action of `live.py`, whose state here is a number below 2^32.

fn answer(seed: u32) {
    let first = rules::table(seed)[0];
    println!("{seed} {} {} {} {} {} {}", shapes::LABEL, seed.wrapping_add(shapes::AWARD), first.tag as u64,
             first.score, rules::width(), rules::total(seed));
}

fn main() {
    let action = std::env::args().nth(1);
    let mut line = String::new();
    while std::io::stdin().read_line(&mut line).unwrap() > 0 {
        let text = line.trim();
        let seed = if text == "null" { 0 } else { text.parse::<u32>().unwrap() };
        match action.as_deref() {
            None => answer(seed),
            Some("migrate") => println!("{seed}"),
            Some("step") => println!("{}", rules::total(seed) as u32 ^ shapes::AWARD),
            Some(_) => panic!("unknown action"),
        }
        line.clear();
    }
}
