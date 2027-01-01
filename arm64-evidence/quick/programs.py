#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write the program that run.py builds with rustc, the baseline generator and Quick.

    programs.py OUT          main.rt, a module for each class of operations, and lists of its traps
    programs.py OUT --rust   the same program for rustc

Each function under test is `#[inline(never)]` and is called through a
pointer, so that no compiler knows its arguments. The program prints one line
for each: its name, how many words it gave, and a digest of them.

    program CLASS             every function of the class
    program CLASS NAME        one function, with every word that it gave
    program CLASS trap N      the Nth case in CLASS.traps, which has to stop the process
"""

import argparse
from pathlib import Path

import indexed
import indirect
import frames
import mixed
import overflow
import shifts

PARTS = {"overflow": overflow, "shifts": shifts, "frames": frames, "indirect": indirect,
         "indexed": indexed, "mixed": mixed}

PRELUDE = """
use std::hint::black_box;

/// What the calls of one function gave.
struct Seen {
    digest: u64,
    count: u64,
    shows: bool,
}

impl Seen {
    #[inline(never)]
    fn word(&mut self, value: u64) {
        self.digest = self.digest.wrapping_mul(31).wrapping_add(value);
        self.count += 1;
        if self.shows {
            println!("    {value:#x}");
        }
    }
}

trait Words {
    fn show(self, seen: &mut Seen);
}

macro_rules! in_one_word {
    ($($t:ty),*) => {$(
        impl Words for $t {
            fn show(self, seen: &mut Seen) {
                seen.word(self as u64);
            }
        }
    )*};
}

in_one_word!(u8, u16, u32, u64, usize, i8, i16, i32, i64, isize, bool);

impl Words for u128 {
    fn show(self, seen: &mut Seen) {
        seen.word(self as u64);
        seen.word((self >> 64) as u64);
    }
}

impl Words for i128 {
    fn show(self, seen: &mut Seen) {
        (self as u128).show(seen);
    }
}

impl Words for f32 {
    fn show(self, seen: &mut Seen) {
        seen.word(self.to_bits() as u64);
    }
}

impl Words for f64 {
    fn show(self, seen: &mut Seen) {
        seen.word(self.to_bits());
    }
}

impl Words for () {
    fn show(self, seen: &mut Seen) {
        seen.word(77);
    }
}

impl<T: Words> Words for Option<T> {
    fn show(self, seen: &mut Seen) {
        match self {
            Some(it) => {
                seen.word(1);
                it.show(seen);
            }
            None => seen.word(0),
        }
    }
}

impl<A: Words, B: Words> Words for (A, B) {
    fn show(self, seen: &mut Seen) {
        self.0.show(seen);
        self.1.show(seen);
    }
}

/// Which functions to run.
struct Out {
    only: Option<String>,
}

impl Out {
    fn start(&self, name: &str) -> Option<Seen> {
        match &self.only {
            Some(only) if only.as_str() != name => None,
            only => Some(Seen { digest: 0, count: 0, shows: only.is_some() }),
        }
    }

    fn end(&self, name: &str, seen: Seen) {
        println!("{name} {} {:016x}", seen.count, seen.digest);
    }
}

/// The next number of a fixed sequence.
fn next(state: &mut u64) -> u64 {
    *state ^= *state << 13;
    *state ^= *state >> 7;
    *state ^= *state << 17;
    *state
}
"""

START = """
pub fn start(first: Option<String>, second: Option<String>) {
    if let (Some(_), Some(number)) = (&first, &second) {
        trap(number.parse::<usize>().unwrap());
        println!("survived");
        return;
    }
    run(&Out { only: first });
}
"""


def main_module(is_rust=False):
    """The root of the program, which runs one class."""
    arms = "".join(f'        "{name}" => {name}::start(first, second),\n' for name in PARTS)
    return (f"// SPDX-License-Identifier: Apache-2.0\n// Written by programs.py.\n{head(is_rust)}\n\n"
            + "".join(f"mod {name};\n" for name in PARTS) + """
fn main() {
    let mut words = std::env::args();
    words.next();
    let class = words.next().unwrap();
    let first = words.next();
    let second = words.next();
    match class.as_str() {
""" + arms + """        _ => println!("no such class"),
    }
}
""")


def head(is_rust):
    return "#![allow(warnings, clippy::all)]" if is_rust else "#![dialect(Rust)]"


def program(name, is_rust=False):
    """The text of one module, the functions that it tests and the names of its traps."""
    part = PARTS[name].Part()
    part.write()
    # A long function would test the limits of the generators, so the calls are in groups.
    groups = [part.runs[at:at + 40] for at in range(0, len(part.runs), 40)]
    runs = "\n".join(f"#[inline(never)]\nfn run_{n}(out: &Out) {{\n    " + "\n    ".join(group) + "\n}\n"
                     for n, group in enumerate(groups))
    cases = [part.traps[at:at + 40] for at in range(0, len(part.traps), 40)]
    traps = "\n".join(f"#[inline(never)]\nfn trap_{n}(number: usize) {{\n    match number {{\n"
                      + "".join(f"        {40 * n + at} => {{ {code} }}\n" for at, (_, code) in enumerate(group))
                      + "        _ => {}\n    }\n}\n" for n, group in enumerate(cases))
    text = (f"// SPDX-License-Identifier: Apache-2.0\n// Written by programs.py: {part.about}.\n{head(is_rust)}\n{PRELUDE}\n"
            + "\n".join(part.items) + "\n" + runs + "\nfn run(out: &Out) {\n"
            + "".join(f"    run_{n}(out);\n" for n in range(len(groups))) + "}\n\n" + traps
            + "\nfn trap(number: usize) {\n" + "".join(f"    trap_{n}(number);\n" for n in range(len(cases)))
            + "}\n" + START)
    return text, part.names, [label for label, _ in part.traps]


def write(out, is_rust=False):
    """Writes the program into a folder. Gives its root, and the functions and traps of each class."""
    out.mkdir(parents=True, exist_ok=True)
    end, classes = (".rs" if is_rust else ".rt"), {}
    for name in PARTS:
        text, names, traps = program(name, is_rust)
        (out / (name + end)).write_text(text)
        (out / (name + ".traps")).write_text("".join(it + "\n" for it in traps))
        classes[name] = (names, traps)
    root = out / ("main" + end)
    root.write_text(main_module(is_rust))
    return root, classes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rust", action="store_true")
    options = parser.parse_args()
    for name, (names, traps) in write(options.out, options.rust)[1].items():
        print(f"{name}: {len(names)} functions, {len(traps)} traps")


if __name__ == "__main__":
    main()
