#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write a program with two atomic operations after each other, on two words.

    pairs.py OUT [--rust]

The orderings are acquire and release (`ra`), `SeqCst` on both (`sc`), and
relaxed with a `SeqCst` fence between them (`fence`). trace.py asks which
of the two operations' reads and writes the machine code keeps in order.
"""

import argparse
from pathlib import Path
from typing import NamedTuple

import cells as C
from matrix import names, operation

TYPES = ("u8", "u16", "u32", "u64")
EACH = ("load", "store", "swap", "compare_exchange", "fetch_or")
BETWEEN = ("ra", "sc", "fence")


class Pair(NamedTuple):
    type: str
    one: str
    two: str
    order: str

    @property
    def name(self):
        return f"{self.type}_{self.one}_{self.two}_{self.order}"


PAIRS = [Pair(t, one, two, order) for t in TYPES for one in EACH for two in EACH for order in BETWEEN]


def inputs(t):
    """Each word's first value, and then the operands. A `compare_exchange` meets both outcomes."""
    top = C.edges(t)[3]
    return [(0, 0, 0, 1), (0, top, 0, 1), (top, 0, 0, 1), (top, top, 0, 1), (top, top, top, 0)]


def function(pair):
    A, T = C.ATOMIC[pair.type], C.RUST[pair.type]
    order = "rlx" if pair.order == "fence" else pair.order
    fence = "fence(SeqCst);\n    " if pair.order == "fence" else ""
    one, two = (operation(C.Cell("", pair.type, op, order)) for op in (pair.one, pair.two))
    return f"""#[inline(never)]
fn {pair.name}(x: *const {A}, y: *const {A}, a: {T}, b: {T}) -> u64 {{
    let (x, y) = unsafe {{ (&*x, &*y) }};
    let _ = (a, b);
    let it = x;
    let one: u64 = {one};
    {fence}let it = y;
    let two: u64 = {two};
    one.wrapping_mul(31).wrapping_add(two)
}}
"""


def results(pair, given):
    x, y, a, b = given
    last_x, one, _ = C.apply(pair.type, pair.one, x, a, b)
    last_y, two, _ = C.apply(pair.type, pair.two, y, a, b)
    return (one * 31 + two) & C.MASK, last_x, last_y


def driver(t):
    n = names(t)
    T, A = n["T"], n["A"]
    rows = ", ".join(str(row) for row in inputs(t))
    return f"""fn drive_{t}(name: &str, pair: fn(*const {A}, *const {A}, {T}, {T}) -> u64) {{
    let inputs: [({T}, {T}, {T}, {T}); {len(inputs(t))}] = [{rows}];
    let mut digest: u64 = 0;
    for (x, y, a, b) in inputs {{
        let (x, y) = ({n['N']}::new(x), {n['N']}::new(y));
        for value in [pair(&x, &y, a, b), x.load(SeqCst) as u64, y.load(SeqCst) as u64] {{
            digest = digest.wrapping_mul(31).wrapping_add(value);
        }}
    }}
    println!("{{name}} {{digest}}");
}}
"""


def program(is_rust=False):
    text = ["// SPDX-License-Identifier: Apache-2.0", "// Written by pairs.py.",
            "#![allow(unused, clippy::all)]" if is_rust else "#![dialect(Rust)]", """
use std::sync::atomic::Ordering::{AcqRel, Acquire, Relaxed, Release, SeqCst};
use std::sync::atomic::*;
"""]
    text += map(function, PAIRS)
    text += map(driver, TYPES)
    text.append("fn run() {\n" + "\n".join(f'    drive_{p.type}("{p.name}", {p.name});' for p in PAIRS) + "\n}\n")
    text.append("fn main() {\n    std::thread::scope(|scope| {\n        scope.spawn(|| run());\n    });\n}\n")
    return "\n".join(text)


def output():
    return "".join(f"{p.name} {C.digest(v for row in inputs(p.type) for v in results(p, row))}\n" for p in PAIRS)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rust", action="store_true")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    (options.out / ("pairs.rs" if options.rust else "pairs.rt")).write_text(program(options.rust))
    (options.out / "pairs.expected").write_text(output())
    print(f"{len(PAIRS)} functions, each with two atomic operations")


if __name__ == "__main__":
    main()
