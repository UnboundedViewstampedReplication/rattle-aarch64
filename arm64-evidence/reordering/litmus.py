#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write the program that races two threads on two words, and judge what it saw.

    litmus.py OUT          writes OUT/litmus.rt
    litmus.py OUT --rust   writes OUT/litmus.rs, the same program for rustc

Each test is a pair of functions that two threads run at the same time on the
words `x` and `y`, which start at 0. An outcome is what the first and the
second function returned, and what `x` and `y` hold at the end. A function
returns what it read, or twice its first read and its second. The outcome is
a witness of reordering if no way to interleave the two functions gives it.
"""

import argparse
from itertools import combinations
from pathlib import Path

# What each thread does. ("x", 2) writes 2 to x, and "x" reads it.
SHAPES = {
    "message": ((("x", 1), ("y", 1)), ("y", "x")),  # MP. Data, then a flag.
    "stores": ((("x", 1), ("y", 2)), (("y", 1), ("x", 2))),  # 2+2W. Two stores each.
    "observe": ((("x", 2), ("y", 1)), ("y", ("x", 1))),  # S. A store after the other's store was seen.
    "replace": ((("x", 1), ("y", 1)), (("y", 2), "x")),  # R
    "buffer": ((("x", 1), "y"), (("y", 1), "x")),  # SB. A store, then a load.
    "loads": (("x", ("y", 1)), ("y", ("x", 1))),  # LB. A load, then a store.
}
# How a test accesses the words: a store, a load, and what stands between the two.
KINDS = {
    "ra": ("{at}.store({value}, Release);", "{at}.load(Acquire)", ""),
    "sc": ("{at}.store({value}, SeqCst);", "{at}.load(SeqCst)", ""),
    "rmw": ("{at}.swap({value}, AcqRel);", "{at}.fetch_add(0, AcqRel)", ""),
    "fence": ("*{word} = {value};", "*{word}", "fence(SeqCst);"),
    "plain": ("*{word} = {value};", "*{word}", ""),
}
# `record` sends eight plain words behind a flag, and its reader says 2 if any of them is old.
FLAGS = ("ra", "sc", "plain")
WORDS = (0, 5, 10, 15, 32, 37, 42, 47)
NAMES = [f"{shape}_{kind}" for shape in SHAPES for kind in KINDS] + [f"record_{kind}" for kind in FLAGS]


def access(kind, operation, result="seen"):
    store, load, _ = KINDS[kind]
    name = operation if isinstance(operation, str) else operation[0]
    places = {"at": f"(*({name} as *const AtomicU32))", "word": name}
    if isinstance(operation, str):
        return f"let {result} = {load.format(**places)};", result
    return store.format(value=operation[1], **places), None


def function(name, side, is_rust):
    shape, kind = name.split("_")
    if shape == "record":
        if side == 0:
            lines = [f"*x.add({at}) = 1;" for at in WORDS] + [access(kind, ("y", 1))[0]]
        else:
            words = " + ".join(f"*x.add({at})" for at in WORDS)
            lines = [access(kind, "y")[0], "if seen == 0 { return 0; }",
                     f"if {words} == {len(WORDS)} {{ 1 }} else {{ 2 }}"]
        result = "0" if side == 0 else None
    else:
        (first, a), (second, b) = (access(kind, *it) for it in zip(SHAPES[shape][side], ("first", "second")))
        lines, result = [first, KINDS[kind][2], second], f"{a} * 2 + {b}" if a and b else a or b or "0"
    body = "\n        ".join(filter(None, [*lines, result]))
    # rustc drops the names of equal functions otherwise.
    start = "#[inline(never)]\n" + "#[no_mangle]\n" * is_rust
    return f"""{start}fn {name}_{side}(x: *mut u32, y: *mut u32) -> u32 {{
    unsafe {{
        {body}
    }}
}}
"""


PROGRAM = """
use std::hint::spin_loop;
use std::sync::atomic::Ordering::{AcqRel, Acquire, Relaxed, Release, SeqCst};
use std::sync::atomic::{fence, AtomicU32};

/// Pairs of `x` and `y` in one round.
const PAIRS: usize = 128;
/// Words from one pair to the next. `x`, `x + 32` and `y` lie on cache lines of their own.
const STRIDE: usize = 128;

type Side = fn(*mut u32, *mut u32) -> u32;

struct Ground {
    words: Vec<AtomicU32>,
    seen: Vec<AtomicU32>,
    arrived: Vec<AtomicU32>,
}

fn zeros(count: usize) -> Vec<AtomicU32> {
    let mut all = Vec::new();
    for _ in 0..count {
        all.push(AtomicU32::new(0));
    }
    all
}

/// How often each outcome came up, and in which round first.
struct Tally {
    counts: Vec<u64>,
    first: Vec<u32>,
}

/// Waits until the other thread is here too.
fn meet(ground: &Ground, me: usize, turn: &mut u32) {
    *turn += 1;
    ground.arrived[me * 32].store(*turn, Release);
    let mut waited: u32 = 0;
    while ground.arrived[(1 - me) * 32].load(Acquire) < *turn {
        waited += 1;
        spin_loop();
        // On a busy machine the other thread may wait for a core. To give up this one too early keeps them apart.
        if waited % 1000000 == 0 {
            std::thread::yield_now();
        }
    }
}

/// Brings a word into this thread's cache, for reading or for writing.
fn touch(word: &AtomicU32, way: u32) {
    if way == 1 {
        word.load(Relaxed);
    } else if way == 2 {
        word.fetch_add(0, Relaxed);
    }
}

fn play(ground: &Ground, me: usize, side: Side, rounds: u32, seed: u32, tally: &mut Tally) {
    let mut turn: u32 = 0;
    // Both threads draw the same numbers.
    let mut random: u32 = seed;
    for round in 0..rounds {
        random ^= random << 13;
        random ^= random >> 17;
        random ^= random << 5;
        let mine = random >> (8 * me as u32);
        if (random >> 16) as usize % 2 == me {
            for word in &ground.words {
                word.store(0, Relaxed);
            }
        }
        meet(ground, me, &mut turn);
        for pair in 0..PAIRS {
            touch(&ground.words[pair * STRIDE], mine & 3);
            touch(&ground.words[pair * STRIDE + 64], mine >> 2 & 3);
        }
        meet(ground, me, &mut turn);
        // In half of the rounds the threads wait for each other before each pair, and in the others they run freely.
        let is_close = random >> 17 & 1 == 0;
        for pair in 0..PAIRS {
            if is_close {
                meet(ground, me, &mut turn);
                for _ in 0..(mine >> 4 & 7) * (pair as u32 & 3) {
                    spin_loop();
                }
            }
            let x = &raw const ground.words[pair * STRIDE] as *mut u32;
            let y = &raw const ground.words[pair * STRIDE + 64] as *mut u32;
            ground.seen[me * STRIDE * 2 + pair].store(side(x, y), Relaxed);
        }
        meet(ground, me, &mut turn);
        if me == 0 {
            for pair in 0..PAIRS {
                let mut outcome: usize = 0;
                for word in [&ground.seen[pair], &ground.seen[STRIDE * 2 + pair],
                             &ground.words[pair * STRIDE], &ground.words[pair * STRIDE + 64]] {
                    outcome = outcome * 4 + word.load(Relaxed).min(3) as usize;
                }
                if tally.counts[outcome] == 0 {
                    tally.first[outcome] = round;
                }
                tally.counts[outcome] += 1;
            }
        }
        meet(ground, me, &mut turn);
    }
}

fn race(name: &str, sides: [Side; 2], rounds: u32, seed: u32) {
    let ground = Ground { words: zeros(PAIRS * STRIDE), seen: zeros(STRIDE * 4), arrived: zeros(64) };
    let mut tally = Tally { counts: vec![0; 256], first: vec![0; 256] };
    std::thread::scope(|scope| {
        let theirs = &ground;
        let other = sides[1];
        scope.spawn(move || {
            let mut unused = Tally { counts: Vec::new(), first: Vec::new() };
            play(theirs, 1, other, rounds, seed, &mut unused);
        });
        play(&ground, 0, sides[0], rounds, seed, &mut tally);
    });
    let mut line = String::from(name);
    for outcome in 0..256usize {
        let count = tally.counts[outcome];
        if count != 0 {
            let first = tally.first[outcome];
            line.push_str(&format!(" {}{}{}{}:{}:{}", outcome >> 6, outcome >> 4 & 3, outcome >> 2 & 3, outcome & 3,
                                   count, first));
        }
    }
    println!("{line}");
}

fn main() {
    let word = |at: usize| std::env::args().nth(at).unwrap();
    let rounds: u32 = word(1).parse().unwrap();
    let seed: u32 = word(2).parse().unwrap();
"""


def program(is_rust=False):
    text = ["// SPDX-License-Identifier: Apache-2.0", "// Written by litmus.py.",
            "#![allow(unused, clippy::all)]" if is_rust else "#![dialect(Rust)]"]
    runs = "".join(f'    race("{name}", [{name}_0, {name}_1], rounds, seed);\n' for name in NAMES)
    return "\n".join(text) + PROGRAM + runs + "}\n\n" + "\n".join(
        function(n, side, is_rust) for n in NAMES for side in (0, 1))


def allowed(name):
    """The outcomes of all interleavings, as the program writes them."""
    shape = name.split("_")[0]
    if shape == "record":
        return {"0011", "0111"}
    sides = SHAPES[shape]
    found = set()
    for own in combinations(range(4), 2):
        steps = [iter(side) for side in sides]
        words, seen = {"x": 0, "y": 0}, [0, 0]
        for at in range(4):
            side = 0 if at in own else 1
            it = next(steps[side])
            if isinstance(it, str):
                seen[side] = 2 * seen[side] + words[it]
            else:
                words[it[0]] = it[1]
        found.add(f"{seen[0]}{seen[1]}{words['x']}{words['y']}")
    return found


def judge(output):
    """For each test: the pairs raced, how often each interleaving came up, and the witnesses with their first round."""
    results = {}
    for line in output.splitlines():
        name, *outcomes = line.split()
        counts = {code: (int(count), int(first)) for code, count, first in (it.split(":") for it in outcomes)}
        good = allowed(name)
        results[name] = {
            "pairs": sum(count for count, _ in counts.values()),
            "interleavings": {code: counts.get(code, (0, 0))[0] for code in sorted(good)},
            "witnesses": {code: {"count": count, "first_round": first}
                          for code, (count, first) in sorted(counts.items()) if code not in good},
        }
    if list(results) != NAMES:
        raise ValueError("the program did not report every test")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rust", action="store_true")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    (options.out / ("litmus.rs" if options.rust else "litmus.rt")).write_text(program(options.rust))
    print(f"{len(NAMES)} tests")


if __name__ == "__main__":
    main()
