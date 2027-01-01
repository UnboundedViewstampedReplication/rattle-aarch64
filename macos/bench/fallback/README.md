# What each generator leaves to the baseline

Rattle has three generators for ARM64: the baseline, Quick (the default) and O3. A function that Quick or O3
can't compile goes to the baseline generator, whose code is right but slow. Here five programs show which
functions those are, why, how large the code is, and how much of each run is spent there. So a slow result can
be put down to O3's own code or to the baseline's.

The programs are the zlib example's [compress and decompress](../../compression/README.md), and
[trees](programs/trees.rs), [numbers](programs/numbers.rs) and [atomics](programs/atomics.rs), which are small.
rustc and Rattle compile the same sources of those three.

## With proofs for the three operations, 30 December 2026

O3 on arm64 now proves `Cvtdq2ps`, `Pmaddwd` and `Pmuludq`, so it compiles the functions that it left to the
baseline. 0.4.1 has these proofs. In `compress` and `decompress` it leaves none, where 0.4.0 leaves six
and one.

| Run | 0.4.0 O3 | 0.3.2 O3 | O3 now | Quick now |
| --- | ---: | ---: | ---: | ---: |
| compress, level 1 | 53.5 | 29.5 | 30.7 | 68.7 |
| compress, level 6 | 365.3 | 92.1 | 98.8 | 298.8 |
| compress, level 9 | 604.0 | 168.0 | 180.0 | 490.5 |
| decompress | 42.2 | 18.9 | 18.7 | 75.8 |

Median million cycles on an M2 Max, from 7 rounds in which the builds took turns. All builds wrote the same
bytes. The compiler for "now" was built from the source with the proofs.

The rest of this page was measured before those proofs.

## Findings before the proofs

- **O3 left the hot loops of compression to the baseline.** It declined six functions of `compress` and one
  of `decompress`. They were 1.4 to 19.7 % of the code, and 55 to 74 % of the instructions that run.
- **Those runs took 1.5 to 3.9 times the cycles that they took with the O3 of a day earlier**, which left nothing
  to the baseline here. At levels 6 and 9 O3 was slower than Quick.
- **The cause was three vector operations.** Since 0e862899b, "Prove the arm64 generators and both executable
  builders", O3 declined a function with a vector operation that had no proof yet (`is_declined` in
  [walk.rt](../../../rattle/compiler/backend/aarch64/o3/assemble/src/walk.rt)). The earlier O3 used `Cvtdq2ps`,
  `Pmaddwd` or `Pmuludq` in exactly the functions that O3 declined, and in no other function of the five
  programs.
- **Trees, numbers and atomics lost nothing.** O3 compiled all their functions, and ran the same number of
  instructions as before.
- **Quick leaves 7 to 50 functions of each program**, most of them generic library code that callers share. They
  matter in two places: `hurry` is 28 % of compress at level 6 and 16 % at level 9, and `first_place` is 5 % of
  numbers.

## Functions and size

| Program | Build | Own functions | Left to the baseline | Thunks | Linker's | Code, bytes | Left, of the bytes | Code over rustc's |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `compress` | baseline | 859 | 0 | 336 | 139 | 619,864 | 0 | 2.12 |
| `compress` | quick | 259 | 11 | 6 | 138 | 302,260 | 15.0 % | 1.03 |
| `compress` | O3 | 164 | 6 | 2 | 139 | 267,532 | 19.7 % | 0.91 |
| `compress` | earlier O3 | 170 | 0 | 2 | 139 | 256,384 | 0 | 0.88 |
| `decompress` | baseline | 554 | 0 | 157 | 139 | 260,088 | 0 | 1.13 |
| `decompress` | quick | 160 | 7 | 2 | 139 | 162,408 | 1.3 % | 0.70 |
| `decompress` | O3 | 102 | 1 | 2 | 139 | 125,316 | 1.4 % | 0.54 |
| `decompress` | earlier O3 | 103 | 0 | 2 | 139 | 124,900 | 0 | 0.54 |
| `trees` | baseline | 1012 | 0 | 344 | 138 | 422,388 | 0 | 1.82 |
| `trees` | quick | 243 | 24 | 11 | 138 | 240,136 | 6.5 % | 1.03 |
| `trees` | O3 | 186 | 0 | 5 | 138 | 146,020 | 0 | 0.63 |
| `trees` | earlier O3 | 186 | 0 | 5 | 138 | 145,460 | 0 | 0.63 |
| `numbers` | baseline | 959 | 0 | 334 | 138 | 400,528 | 0 | 1.62 |
| `numbers` | quick | 265 | 25 | 12 | 138 | 255,228 | 8.1 % | 1.03 |
| `numbers` | O3 | 182 | 0 | 5 | 138 | 179,932 | 0 | 0.73 |
| `numbers` | earlier O3 | 182 | 0 | 5 | 138 | 178,764 | 0 | 0.72 |
| `atomics` | baseline | 831 | 0 | 264 | 138 | 326,548 | 0 | 1.37 |
| `atomics` | quick | 230 | 50 | 24 | 138 | 212,368 | 11.6 % | 0.89 |
| `atomics` | O3 | 202 | 0 | 17 | 138 | 160,188 | 0 | 0.67 |
| `atomics` | earlier O3 | 202 | 0 | 17 | 138 | 159,628 | 0 | 0.67 |

"Own" is the build's own generator. A thunk is where a call through a pointer enters, and always comes from the
baseline generator. The linker's routines are the runtime's, and no generator makes them. Rust's size is the text
section of its Mac program. Sizes include the library code that each program uses.

| Build | Reason | Functions |
| --- | ---: | ---: |
| quick | generic code that callers share: the compiler gives no note | 46 |
| quick | the flat backend: it has no code for one of its operations on vectors | 9 |
| O3 | assembly: a table has no room, or an instruction has no encoding | 6 |

These are different functions over the five programs, with the compiler's own words for the reason. It gives none
for shared generic code, which its `--notes` don't list. O3's reason is a general one, so the next table says what
the six have in common. [code.json](results/code.json) names every function.

| Function | Bytes | Bytes, earlier O3 | Operation without a proof | Programs |
| --- | ---: | ---: | ---: | ---: |
| `blocks::cuts::impl-Marks::price` | 4,276 | 2,656 | Cvtdq2ps (scvtf) | `compress` |
| `blocks::block::write_block` | 13,296 | 5,856 | Pmuludq (umull) | `compress` |
| `deflate::lazy::search` | 4,992 | 3,584 | Cvtdq2ps (scvtf) | `compress` |
| `deflate::planned::search` | 27,876 | 26,992 | Cvtdq2ps (scvtf) | `compress` |
| `deflate::planned::lay_out` | 676 | 1,392 | Cvtdq2ps (scvtf) | `compress` |
| `checksum::block` | 1,708 | 1,328 | Pmaddwd (smull) | `compress`, `decompress` |

## Where the instructions run

| Run | Build | Million instructions | Own code | Left to the baseline | Linker's and thunks |
| --- | ---: | ---: | ---: | ---: | ---: |
| compress, level 1 | quick | 333 | 99.8 % | 0 | 0.2 % |
| compress, level 1 | O3 | 237 | 44.9 % | 55.1 % | 0.1 % |
| compress, level 1 | earlier O3 | 111 | 100.0 % | 0 | < 0.1 % |
| compress, level 6 | quick | 1,622 | 72.4 % | 27.5 % | 0.1 % |
| compress, level 6 | O3 | 1,655 | 26.5 % | 73.5 % | < 0.1 % |
| compress, level 6 | earlier O3 | 501 | 100.0 % | 0 | < 0.1 % |
| compress, level 9 | quick | 2,500 | 83.7 % | 16.2 % | 0.1 % |
| compress, level 9 | O3 | 2,636 | 28.5 % | 71.5 % | < 0.1 % |
| compress, level 9 | earlier O3 | 847 | 100.0 % | 0 | < 0.1 % |
| decompress | quick | 354 | 99.7 % | 0 | 0.3 % |
| decompress | O3 | 201 | 36.2 % | 63.8 % | < 0.1 % |
| decompress | earlier O3 | 77 | 100.0 % | 0 | < 0.1 % |
| trees | quick | 1,962 | 99.9 % | < 0.1 % | 0.1 % |
| trees | O3 | 495 | 100.0 % | 0 | < 0.1 % |
| trees | earlier O3 | 495 | 100.0 % | 0 | < 0.1 % |
| numbers | quick | 435 | 94.1 % | 4.8 % | 1.1 % |
| numbers | O3 | 232 | 99.9 % | 0 | 0.1 % |
| numbers | earlier O3 | 232 | 99.9 % | 0 | 0.1 % |
| atomics | quick | 370 | 100.0 % | < 0.1 % | < 0.1 % |
| atomics | O3 | 267 | 99.9 % | 0 | 0.1 % |
| atomics | earlier O3 | 267 | 99.9 % | 0 | 0.1 % |

These are exact counts of a Linux build of the same code, under QEMU. No instruction ran outside the
functions of the first table. Rust's programs aren't in it, since their functions have no such split.

| Run | Left by | Function | Calls | Million instructions | From the earlier O3 |
| --- | ---: | ---: | ---: | ---: | ---: |
| compress, level 1 | O3 | `checksum::block` | 938 | 128.3 | 3.8 |
| compress, level 1 | O3 | `blocks::block::write_block` | 30 | 2.5 | 0.3 |
| compress, level 6 | quick | `deflate::planned::hurry` | 2,864 | 446.3 | 69.2 |
| compress, level 6 | O3 | `deflate::planned::lay_out` | 938 | 518.4 | 25.0 |
| compress, level 6 | O3 | `deflate::planned::search` | 1 | 372.2 | 22.3 |
| compress, level 6 | O3 | `blocks::cuts::impl-Marks::price` | 4,142 | 188.9 | 10.8 |
| compress, level 6 | O3 | `checksum::block` | 938 | 128.3 | 3.8 |
| compress, level 9 | quick | `deflate::planned::hurry` | 2,864 | 404.5 | 62.7 |
| compress, level 9 | O3 | `deflate::planned::lay_out` | 1,876 | 1,036.9 | 50.0 |
| compress, level 9 | O3 | `deflate::planned::search` | 1 | 372.3 | 22.4 |
| compress, level 9 | O3 | `blocks::cuts::impl-Marks::price` | 7,443 | 339.3 | 19.3 |
| compress, level 9 | O3 | `checksum::block` | 938 | 128.3 | 3.8 |
| decompress | O3 | `checksum::block` | 938 | 128.3 | 3.8 |
| numbers | quick | `core::slice::words::first_place` | 50,000 | 20.7 | 4.3 |

These are the fallbacks with at least 1 % of a run's instructions. The counts leave out what a function calls.
O3 puts more of the callees into the function than Quick does, so for Quick's two the difference is larger than
it looks.

## Cycles

| Run | rust | baseline | quick | O3 | earlier O3 | O3 over earlier O3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| compress, level 1 | 49 | 2,790 | 100 | 71 | 46 | 1.53 (1.28-2.18) |
| compress, level 6 | 151 | 14,133 | 449 | 470 | 119 | 3.94 (3.02-4.47) |
| compress, level 9 | 255 | 26,954 | 716 | 815 | 225 | 3.57 (3.19-4.40) |
| decompress | 37 | 1,846 | 142 | 69 | 34 | 2.09 (1.53-2.46) |
| trees | 382 | 4,838 | 827 | 370 | 375 | 0.94 (0.84-1.18) |
| numbers | 92 | 1,444 | 188 | 145 | 144 | 1.00 (0.92-1.12) |
| atomics | 322 | 1,202 | 435 | 436 | 329 | 1.12 (0.60-1.93) |

Median million cycles on an M2 Max, from 11 rounds (3 for the baseline build) in which the builds took turns. The
last column is the ratio within a round, with the least and the most. The Mac was very busy, with a load of 288 to
325, so small differences say nothing, and those of atomics, whose threads share their cells, least of all.
Instructions are steadier: today's O3 retires 1.9, 3.2, 3.1 and 2.2 times those of the earlier O3 in the first four
rows, and the same number in the others. [cycles.json](results/cycles.json) has every sample.

## Time on one of GitHub's Macs

| Run | rust | baseline | quick | O3 | earlier O3 | O3 over earlier O3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| compress, level 1 | 22 | 1,067 | 53 | 38 | 25 | 1.59 |
| compress, level 6 | 66 | 6,115 | 224 | 237 | 53 | 4.13 |
| compress, level 9 | 98 | 12,621 | 323 | 372 | 86 | 3.94 |
| decompress | 22 | 615 | 85 | 32 | 20 | 1.64 |
| trees | 177 | 1,979 | 458 | 166 | 175 | 0.95 |
| numbers | 41 | 481 | 84 | 59 | 59 | 0.99 |
| atomics | 107 | 384 | 132 | 128 | 124 | 1.02 |

Median milliseconds, with the start of the process, from 21 rounds (6 for the baseline build) on a `macos-26`
machine, which is a virtual M1 and counts no cycles. Its load fell from 175 to 9 during the run, so here too only
the large differences count. They are the same as in cycles. [times-1.json](results/times-1.json) has every sample.

## Next to the peer's report

[Punnerud's status](https://github.com/punnerud/rattle-mpe/blob/34685c235cdf5c1be1d395e260a3e2988b57c8e2/rattle/docs/STATUS.md#L183-L237)
covers the same five kinds of work with other programs and inputs, so only the pattern compares. Its O3 hands one or
two functions of a program to Quick and none to the baseline. In an older version there, the baseline had 57 % of
compress's code and nearly all of its time. Here O3 hands a function straight to the baseline, though Quick can
compile all six.

## Run it again

On an Apple Silicon Mac, with a [hosted compiler](../../hosted/README.md) and `zlib-1.4.tar.gz`:

```sh
python3 -B macos/bench/fallback/fallback.py build RATTLE_HOST zlib-1.4.tar.gz OUT
python3 -B macos/bench/fallback/fallback.py earlier OTHER_RATTLE_HOST OUT
python3 -B macos/bench/fallback/fallback.py code OUT
python3 -B macos/bench/fallback/fallback.py measure OUT --rounds 11
```

On Linux, with QEMU 8.2 built with `--target-list=aarch64-linux-user --enable-plugins`, whose sources are in
`QEMU_SOURCE`:

```sh
cc -shared -fPIC -O2 -I QEMU_SOURCE/include/qemu $(pkg-config --cflags glib-2.0) macos/bench/fallback/count.c -o count.so
python3 -B macos/bench/fallback/fallback.py count OUT qemu-aarch64 count.so
python3 -B macos/bench/fallback/fallback.py tables
python3 -B macos/bench/fallback/test_fallback.py
```

The last command also checks that this page has the tables of the results, and that the functions with one of the
three operations are those that O3 declines.

## How a function is sorted

The Linux file of a build names every function. Those of the baseline generator start with the same two
instructions, which Quick never writes, and O3 only in wrappers that end in a known way
([levels.py](../../levels/levels.py)). Every function that the compiler's notes call left had that start. The Mac
program is made from the Linux file, and `fallback.py` checks that both have the same code. In each run, all builds
printed the same.

## Limits

- One size of each input, one Mac for the cycles, and builds without proofs (`--unproved`).
- The earlier compiler is of the `rattle/` tree 77c423930871 (SHA-256 7b65ce9e…), some commits before 0e862899b,
  so the cycles compare every change since then. That the three operations are the cause follows from the source and
  from the six functions, not from a build that differs in nothing else.
- The compiler of today is SHA-256 7f8bf663…, which [arm64-evidence/quick](../../../arm64-evidence/quick/README.md)
  ties to the sources of commit 5472148aa. The programs themselves are in commit d5111cbe989d, which isn't on main.
- `whole`, O3 over the whole program, declines the same functions. It is only in `code.json` and `count.json`.
