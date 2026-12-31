#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# `rattle build` of a program with 4.4 GB of zeroed statics, more than an `adrp` spans, at every level
# and after an edit. No file here holds the zeros. The program runs, so this needs a sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../../../../library/core/core")
mkdir -p "$1"
cd "$1"

cat > low.rt << 'END'
use core::sync::atomic::{AtomicU64, Ordering};

pub const WORDS: usize = 275_000_000;

pub static FIRST: [AtomicU64; WORDS] = [const { AtomicU64::new(0) }; WORDS];

#[inline(never)]
pub fn last<const N: usize>(all: &'static [AtomicU64; N]) -> &'static AtomicU64 { &all[N - 1] }

#[inline(never)]
pub fn put(word: &AtomicU64, value: u64) { word.store(value, Ordering::Relaxed) }
END

# Builds the program and runs it. `main` returns the first argument if the statics are as far apart as they should be.
check() {
    local status=0
    cat > far.rt << END
use core::sync::atomic::{AtomicU64, Ordering};
use low::{FIRST, WORDS};

static SECOND: [AtomicU64; WORDS] = [const { AtomicU64::new(0) }; WORDS];
static TO_SECOND: &'static [AtomicU64; WORDS] = &SECOND;

fn main() -> u8 {
    low::put(low::last(&FIRST), $1 - 12);
    low::put(low::last(&SECOND), 12);

    let ends = [
        &FIRST[0] as *const AtomicU64 as usize,
        &SECOND[0] as *const AtomicU64 as usize,
        &TO_SECOND as *const &[AtomicU64; WORDS] as usize,
    ];
    let (mut low, mut high) = (ends[0], ends[0]);
    for end in ends {
        low = low.min(end);
        high = high.max(end);
    }
    if high - low + 8 * WORDS < 1 << 32 {
        return 1;
    }
    (low::last(&FIRST).load(Ordering::Relaxed) + TO_SECOND[WORDS - 1].load(Ordering::Relaxed)) as u8
}
END
    "$rattle" build --unproved "${@:2}" --crate-name far --output far \
        "core=$core.rti" low=low.rt,core far=far.rt,core,low
    ./far || status=$?
    [[ $status == "$1" ]] || { echo "at '${*:2}' the program exited with $status, not $1"; exit 1; }
}

check 42 --baseline
check 42
check 42 -O3
check 42 -O3 --whole-program
check 42 --incremental
check 43 --incremental
