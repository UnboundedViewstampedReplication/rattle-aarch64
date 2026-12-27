#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write a program whose threads share atomics that live in a function's frame.

    shared.py OUT [--rust]

Each function makes one atomic as a local, lends it to three threads, and
works on it itself at the same time. The final value does not depend on how
the threads interleave, unless an update is lost or torn. `handoff_*` pass
a plain local back and forth, guarded by a local atomic of each width.
"""

import argparse
from pathlib import Path

import cells as C
from matrix import names

HELPERS = 3
ROUNDS = 2001  # Odd, so that toggling a bit in every round leaves it changed.
HANDOFFS = 2000


def steps(t):
    """For each operation: the first value, what thread `k` of four does in round `i`, and the last value."""
    bits = C.WIDTHS[t]
    signed = C.is_signed(t)
    top = 2 ** (bits - 1) - 1 if signed else 2**bits - 1
    ones = -1 if signed else top
    # Each thread has two bits of its own.
    mine = f"((3 as {t}) << (2 * k))"
    own = 0xFF if bits > 8 else C.wrap(t, 0xFF)
    add = [3, 5, 7, 11]
    by = f"[3 as {t}, 5, 7, 11][k as usize]"
    peak = top - 3
    return {
        "fetch_add": (0, f"it.fetch_add({by}, Relaxed);", C.wrap(t, ROUNDS * sum(add))),
        "fetch_sub": (0, f"it.fetch_sub({by}, Relaxed);", C.wrap(t, -ROUNDS * sum(add))),
        "fetch_xor": (0, f"it.fetch_xor({mine}, Relaxed);", C.wrap(t, own)),
        "fetch_or": (0, f"it.fetch_or({mine}, Relaxed);", C.wrap(t, own)),
        "fetch_and": (ones, f"it.fetch_and(!{mine}, Relaxed);", C.wrap(t, ~own)),
        # `nand` with all ones flips every bit, here an even number of times and then once more.
        "fetch_nand": (5, f"it.fetch_nand({ones}, Relaxed); if k == 0 && i == 0 {{ it.fetch_nand({ones}, Relaxed); }}",
                       C.wrap(t, ~5)),
        "fetch_max": (0, f"it.fetch_max({peak} - (i % 100) as {t} + k as {t}, Relaxed);", top),
        "fetch_min": (top, f"it.fetch_min(4 + (i % 100) as {t} - k as {t}, Relaxed);", 1),
        "compare_exchange": (0, f"""let mut seen = it.load(Relaxed);
                while let Err(found) = it.compare_exchange(seen, seen.wrapping_add({by}), AcqRel, Relaxed) {{
                    seen = found;
                }}""", C.wrap(t, ROUNDS * sum(add))),
        "compare_exchange_weak": (0, f"""let mut seen = it.load(Acquire);
                while let Err(found) = it.compare_exchange_weak(seen, seen ^ {mine}, SeqCst, SeqCst) {{
                    seen = found;
                }}""", C.wrap(t, own)),
        "fetch_update": (0, f"let _ = it.fetch_update(SeqCst, Relaxed, |old| Some(old.wrapping_add({by})));",
                         C.wrap(t, ROUNDS * sum(add))),
    }


def contended(t, operation, first, step):
    n = names(t)
    return f"""fn {t}_{operation}_by(it: &{n['A']}, k: u32) {{
    for i in 0..{ROUNDS}u32 {{
        {step}
    }}
}}

#[inline(never)]
fn {t}_{operation}() -> u64 {{
    let own = {n['N']}::new({first});
    std::thread::scope(|scope| {{
        for k in 1..{HELPERS + 1}u32 {{
            let it = &own;
            scope.spawn(move || {t}_{operation}_by(it, k));
        }}
        // The owner reaches it through its own frame.
        let (it, k) = (&own, 0u32);
        for i in 0..{ROUNDS}u32 {{
            {step}
        }}
    }});
    own.load(Relaxed) as u64
}}
"""


def swapping(t):
    """Every value that goes in comes out once, so the sums agree."""
    n = names(t)
    return f"""fn {t}_swap_by(it: &{n['A']}, k: u32) -> u64 {{
    let mut difference: u64 = 0;
    for i in 0..{ROUNDS}u32 {{
        let value = ((i * 4 + k) % 120) as {t};
        difference = difference.wrapping_add(value as u64).wrapping_sub(it.swap(value, AcqRel) as u64);
    }}
    difference
}}

#[inline(never)]
fn {t}_swap() -> u64 {{
    let own = {n['N']}::new(1);
    let difference = AtomicU64::new(1);
    std::thread::scope(|scope| {{
        for k in 1..{HELPERS + 1}u32 {{
            let (it, all) = (&own, &difference);
            scope.spawn(move || {{ all.fetch_add({t}_swap_by(it, k), Relaxed); }});
        }}
        difference.fetch_add({t}_swap_by(&own, 0), Relaxed);
    }});
    difference.load(Relaxed).wrapping_sub(own.load(Relaxed) as u64)
}}
"""


def handoff(t):
    """The owner and a thread take turns to write a plain local. A stale read changes the sum."""
    n = names(t)
    if t == "bool":
        turn = ("false", "true")
    elif t == "ptr":
        turn = ("std::ptr::null_mut()", "std::ptr::without_provenance_mut(8)")
    else:
        turn = ("0", str(C.edges(t)[3]))
    return f"""#[inline(never)]
fn handoff_{t}() -> u64 {{
    let turn: {n['A']} = {n['N']}::new({turn[0]});
    let mut plain: [u64; 2] = [1, 0];
    let shared = Shared(&raw mut plain);
    std::thread::scope(|scope| {{
        let (turn, theirs) = (&turn, &shared);
        scope.spawn(move || {{
            for i in 0..{HANDOFFS}u64 {{
                while turn.load(Acquire) != {turn[1]} {{ std::hint::spin_loop(); }}
                step(theirs, 2 * i + 1);
                turn.store({turn[0]}, Release);
            }}
        }});
        for i in 0..{HANDOFFS}u64 {{
            step(&shared, 2 * i);
            turn.store({turn[1]}, Release);
            while turn.load(Acquire) != {turn[0]} {{ std::hint::spin_loop(); }}
        }}
    }});
    plain[0].wrapping_add(plain[1])
}}
"""


def program(is_rust=False):
    text = ["// SPDX-License-Identifier: Apache-2.0", "// Written by shared.py.",
            "#![allow(unused, clippy::all)]" if is_rust else "#![dialect(Rust)]", """
use std::sync::atomic::Ordering::{AcqRel, Acquire, Relaxed, Release, SeqCst};
use std::sync::atomic::*;

struct Shared(*mut [u64; 2]);

unsafe impl Sync for Shared {}

/// Plain accesses to both words. Only the turn keeps them apart.
#[inline(never)]
fn step(shared: &Shared, round: u64) {
    unsafe {
        let first = (*shared.0)[0];
        let second = (*shared.0)[1];
        (*shared.0)[0] = first.wrapping_mul(31).wrapping_add(round);
        (*shared.0)[1] = second.wrapping_add(first);
    }
}
"""]
    runs, lines = [], []

    def add(name, last):
        runs.append(f'    println!("{name} {{}}", {name}());')
        lines.append(f"{name} {C.word(last)}\n")

    for t in C.INTEGERS:
        for operation, (first, step, last) in steps(t).items():
            text.append(contended(t, operation, first, step))
            add(f"{t}_{operation}", last)
        text.append(swapping(t))
        add(f"{t}_swap", 0)
    first, second = 1, 0
    for i in range(2 * HANDOFFS):
        first, second = (first * 31 + i) & C.MASK, (second + first) & C.MASK
    for t in C.WIDTHS:
        text.append(handoff(t))
        add(f"handoff_{t}", first + second)
    text.append("fn main() {\n" + "\n".join(runs) + "\n}\n")
    return "\n".join(text), "".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rust", action="store_true")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    text, lines = program(options.rust)
    (options.out / ("shared.rs" if options.rust else "shared.rt")).write_text(text)
    (options.out / "shared.expected").write_text(lines)
    print(f"{lines.count(chr(10))} functions, each with a shared atomic in its frame")


if __name__ == "__main__":
    main()
