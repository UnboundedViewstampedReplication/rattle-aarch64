# Fifteen workloads on a Mac

[work.rs](work.rs) is one Rust source with numeric loops, sorting, maps, lookup, parsing, hashing,
trees, a two-thread queue, files, a sieve, compression, decompression, atomics, a histogram and
floating point. rustc (`opt-level=3`, with and without overflow checks) and Rattle (baseline,
Quick, O3 and O3 over the whole program) compile it. [blood/work.blood](blood/work.blood) is the
same in Blood, function by function. [run.py](run.py) runs the programs in turn and fails unless
all of them print the same line for each workload.

```sh
python3 -B macos/bench/workloads/run.py compare --kit PREFIX --fetch-blood \
    --scale 4 --runs 11 --quiet 4 --report REPORT.txt --samples RUNS.json
python3 -B macos/bench/workloads/test_run.py    # which rounds count: needs no Mac
```

The kit needs `rattle-host`. `--fetch-blood` downloads the [pinned
archive](../README.md#run), and without it Blood is left out. In a round each build runs every
workload once, and ratios are taken within a round. `--quiet` is the most load over the last
minute that a round may start and end with. The runner waits for that and leaves out the others.
Time includes starting two processes, `/usr/bin/time` and the program, which the row `start` shows.
Instructions, cycles and memory are what `/usr/bin/time -l` counts.

A Mac that is never quiet can still count. `--busy` takes any load and reports no times. The times
can come from another Mac: `--keep FOLDER` keeps the Rust and Rattle programs, and
`--programs FOLDER` takes them from there, with no compiler but Blood's.

## Results

Measured on 28 December 2026 with rustc 1.100.1, Blood 0.0.25 and the Rattle compiler of 27
December (`rattle-host` 7b65ce9e3e1d, from the `rattle/` tree 77c423930871), at `--scale 4`. All
seven builds printed the same results in every round.

| Record | Machine | Rounds | Load |
| --- | --- | ---: | ---: |
| [times-m1-a.txt](times-m1-a.txt), [times-m1-b.txt](times-m1-b.txt): times | two of GitHub's `macos-26` machines, each a virtual M1 with 3 cores | 11 each | 1.4 to 2.5 |
| [counts-m2.txt](counts-m2.txt): cycles, instructions | M2 Max, macOS 27.3 | 11 | 227 to 497 |

The geometric mean of the ratios to Rust, over the first ten workloads:

| Over Rust's | Rust, overflow checked | Blood | Baseline | Quick | O3 | Whole program |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Time, both machines | 0.96 | 0.95 | 12.4 | 2.14 | 1.10 | 1.11 |
| Time, a and b | 0.98, 0.95 | 0.94, 0.96 | 12.2, 12.9 | 2.08, 2.17 | 1.07, 1.11 | 1.07, 1.13 |
| Cycles | 0.99 | 0.98 | 14.4 | 1.70 | 1.06 | 1.06 |
| Instructions | 1.00 | 0.90 | 24.4 | 2.35 | 1.11 | 1.11 |

Time by workload, the median ratio to Rust in the same round, over the 22 rounds of both machines:

| Workload | Rust, ms | Rust, overflow checked | Blood | Baseline | Quick | O3 | Whole program |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| loops | 157 | 1.02 | 1.00 | 7.93 | 1.16 | 1.01 | 1.02 |
| sort | 1495 | 1.04 | 1.04 | 6.00 | 1.15 | 0.99 | 0.96 |
| maps | 234 | 0.98 | 1.04 | 19.00 | 4.76 | 0.62 | 0.61 |
| lookup | 300 | 0.99 | 0.99 | 17.22 | 2.53 | 1.99 | 2.02 |
| parse | 220 | 0.75 | 0.57 | 18.90 | 2.25 | 0.87 | 0.83 |
| hash | 75 | 1.01 | 0.97 | 10.45 | 1.04 | 1.12 | 1.11 |
| tree | 802 | 0.99 | 0.95 | 13.05 | 1.84 | 0.81 | 0.80 |
| queue | 88 | 0.84 | 1.12 | 18.74 | 3.89 | 2.77 | 3.48 |
| files | 463 | 1.04 | 0.96 | 5.04 | 1.01 | 0.97 | 0.92 |
| sieve | 243 | 1.02 | 1.02 | 23.61 | 7.41 | 0.98 | 1.02 |
| compress | 89 | 1.02 | 0.94 | 10.02 | 1.23 | 1.17 | 1.17 |
| decompress | 81 | 1.00 | 0.99 | 10.05 | 1.09 | 1.05 | 1.04 |
| atomics | 423 | 1.00 | 1.05 | 2.47 | 1.25 | 1.13 | 1.13 |
| histogram | 54 | 1.04 | 1.02 | 24.82 | 2.27 | 1.04 | 1.03 |
| floats | 60 | 1.02 | 0.91 | 15.89 | 2.61 | 1.03 | 1.02 |

Read a small difference only with its range, which the records give for each ratio. In time and in
cycles, every round has O3 below Rust in maps (0.62 of its time), and above it in lookup (1.99) and
the queue (2.77). The whole-program build's medians lie within O3's ranges.

Quick's sieve takes 7.4 times Rust's time on the virtual M1 but 1.4 times its cycles on the M2 Max.
Its inner loop stores each byte with `stlrb`, which waits for every access before it, where O3's
uses a plain `strb`. That may be why, but no run tests it. Without the sieve, Quick's means are
1.86 for time and 1.73 for cycles.

## Limits

- **Times:** virtual machines, not a Mac on a desk. They count neither cycles nor instructions.
  Each JSON file has every run.
- **Counts:** the M2 Max ran many other builds. For a typical workload and build the highest and
  lowest count of instructions are 1.4% apart, but up to 88% for the queue. Cycles are typically
  24% apart, so take them as a rough guide. [counts-m2.json](counts-m2.json) also holds the seconds
  of each run, which show the load and not the programs.
- **Programs:** the baseline, Quick, O3 and whole-program files differ in SHA-256 between the
  records. The counted ones held the path of a folder on that Mac, and were built again without it.
- **Checks:** a `.rs` file is in Rattle's [Rust dialect](../../../rattle/tests/dialect/README.md),
  so an index out of range and an overflow stop these unproved Rattle builds. Blood checks both
  too. rustc at `opt-level=3` checks only the index, so the build with overflow checks is the like
  one. Each `compare` ends by giving both faults to every build.
- **Libraries:** the hash and tree maps, the channel, the allocator and number formatting are each
  language's own. The sort is written out in the source, so it compares compilers.
- **Blood:** it has no atomic maximum, so `atomics` uses a compare and exchange loop.
  `std.sys.Fs.write` syncs twice, which Rust's `fs::write` doesn't, so `files` opens, writes and
  closes instead. It is built with `--release --opt 3 --lto thin`.

[compare-m2.txt](compare-m2.txt) is an older record at a quarter of the sizes, without Blood and the
build with overflow checks. The two sections below are from the same time.

## Fallbacks and code size

```sh
python3 -B macos/bench/workloads/run.py profile --kit PREFIX
```

It builds the same program and says which functions each generator left to the baseline, and why,
the size of the code, and time and instructions for compression, trees, numbers and atomics. In
[profile-m2.txt](profile-m2.txt):

| Build | Code bytes | Left to the baseline |
| --- | ---: | ---: |
| Rust | 281,704 | |
| Baseline | 747,816 | all |
| Quick | 261,464 | 13 |
| O3 | 272,648 | 0 |
| Whole program | 269,624 | 0 |

All 13 fallbacks are Quick's, for operations on vectors, most in the hash tables. `app::maps` is
one, and it costs: that workload takes Quick about six times O3's instructions. So O3's figures
involve no fallback, while Quick's maps measure mostly the baseline. The code sizes include the
linked standard library.

That kit is older than 0e862899b. From there to 0.4.0 O3 left some functions to the baseline too, and
[fallback](../fallback/README.md) shows which and what they cost.

## Seeds and sizes

```sh
python3 -B macos/bench/workloads/run.py seeds --kit PREFIX --runs 5
```

Sorting, a histogram of skewed keys and an exact sum of floating point numbers, over three sizes
and three seeds, each given when the program runs. Each also runs with its input generation
alone, and the difference is the work. [seeds-m2.txt](seeds-m2.txt) gives CPU cycles with the
least and most of five runs. A row whose runs spread over more than a quarter of their median is
marked: 62 of 135 were, mostly the small sizes, under this load. Small differences between
builds, and any work figure near zero, say nothing. The largest sizes are the ones to read.
[inputs](../inputs/README.md) is a later comparison on quiet machines, with Blood, and with the
making of the input timed within the program.
