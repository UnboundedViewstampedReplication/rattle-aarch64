# Fifteen workloads on a Mac

[work.rs](work.rs) is one Rust source with numeric loops, sorting, maps, lookup, parsing, hashing,
trees, a two-thread queue, files, a sieve, compression, decompression, atomics, a histogram and
floating point. rustc (`opt-level=3`) and Rattle (baseline, Quick, O3 and O3 over the whole
program) compile it, and [run.py](run.py) runs the programs in turn and fails unless all five
print the same line for each workload.

```sh
python3 -B macos/bench/workloads/run.py compare --kit PREFIX
```

The kit needs `rattle-host`. Time includes starting the process. Instructions and cycles are what
`/usr/bin/time -l` counts.

## Results

[compare-m2.txt](compare-m2.txt), M2 Max, macOS 27.3, rustc 1.100.1, kit source fa65b7f528c9. The
machine ran other builds, with a load of about 100 to 150, so read instructions first and times
only as a rough guide.

| | O3 instructions over Rust's |
| --- | --- |
| Below Rust | maps 0.8, sieve 0.9 |
| Up to 1.3 | queue, files, sort, compress, decompress, hash, floats, tree, parse |
| Above | loops 1.4, lookup 1.4, histogram 1.6, atomics 2.8 |

The baseline generator retires about 10 to 53 times Rust's instructions.

Blood is not installed on this Mac, so it was not run.

## Limits

One machine, three runs of each, under load. The same source doesn't mean the same checks: rustc
checks every index at run time, and these unproved Rattle builds check none. The standard
libraries differ too, among them the hash and tree maps and the channel.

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
