# How far a result depends on its input

A ratio between two compilers is measured on some input. Here seven kinds of work run on 63 cases
that differ in the kind and size of their input, each with three seeds, so 189 inputs. The seed is
an argument, so no compiler knows the input, and making it is timed apart from the work.

[inputs.rs](inputs.rs) is one source for rustc (`opt-level=3`, with and without overflow checks)
and Rattle (baseline, Quick and O3). [blood/inputs.blood](blood/inputs.blood) is the same in Blood,
function by function. All six programs print the same result for every input.

```sh
python3 -B macos/bench/inputs/inputs.py build PROGRAMS --kit PREFIX --fetch-blood
python3 -B macos/bench/inputs/inputs.py check PROGRAMS
python3 -B macos/bench/inputs/inputs.py time PROGRAMS --rounds 12 --quiet 3 -o TIMES.json
python3 -B macos/bench/inputs/inputs.py report TIMES.json ...    # needs no Mac
python3 -B macos/bench/inputs/test_inputs.py                     # needs no Mac
```

`PROGRAMS` is a new folder, and `PREFIX` holds a compiler with `bin/rattle-host`. A round runs every
input in every program, and ratios are taken within a round. A round counts only if the load of the
last minute is at most `--quiet` before and after it.

## Findings

Measured on 28 December 2026 on two of GitHub's `macos-26` machines, 12 rounds each.
[report.txt](report.txt) has every table.

- **The seed made no difference that these runs can show.** Three seeds change a ratio by a factor of
  1.02 to 1.05 (median), about what a second machine does with the same input. The machines don't
  agree on which seed is the slow one: the correlation is between -0.23 and 0.14.
- **The size moves some ratios up and others down.** O3 takes 1.02 times Rust's time for a histogram
  of 2^20 counters with 10,000 keys, and 1.66 times with 10,000,000. For Quick that is 2.74 and 7.62.
  In the heap sort O3 takes 1.54 times with 10,000 random keys, 1.28 with 1,000,000, and 0.99 with
  4,000,000 in [the fifteen workloads](../workloads/README.md).
- **The kind of input matters most.** It turns a result around: Blood's library sort takes 0.61 of
  Rust's time on 10,000 random keys, and 2.70 times as long when they have only sixteen values.
- **One input per kind of work can give any of several answers.** Over the seven kinds of work, O3's
  geometric mean is 1.21 if each has its best case and 1.54 with its worst. Blood's is 0.91 or 1.26.
- **Making the input can hide the work.** Rising keys take Rust 7 times as long to make as to sort.
  O3 sorts them in 2.1 times Rust's time, but with their making included it takes 0.83 to 0.98.

The factor by which a ratio to Rust changes with one thing, as median and as the most that nine in
ten cases reach, on machine a. Machine b gives about the same.

| Changed | Rust, overflow checked | Blood | Baseline | Quick | O3 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nothing: the rounds in three parts | 1.06, 1.20 | 1.08, 1.19 | 1.09, 1.22 | 1.08, 1.21 | 1.07, 1.25 |
| The machine | 1.02, 1.07 | 1.02, 1.09 | 1.04, 1.09 | 1.03, 1.10 | 1.02, 1.07 |
| The seed | 1.03, 1.09 | 1.04, 1.11 | 1.05, 1.14 | 1.04, 1.11 | 1.03, 1.08 |
| The size | 1.03, 1.15 | 1.06, 1.38 | 1.16, 1.72 | 1.18, 1.94 | 1.10, 1.26 |
| The kind of input | 1.06, 1.40 | 1.28, 3.25 | 1.87, 5.92 | 1.55, 2.65 | 1.13, 1.60 |

The first row has four rounds in each part and the others twelve in each value, so it has more
noise. For the size and the kind, the machines agree with a correlation of 0.88 to 1.00.

## Time of the work, over Rust's

Each entry gives the ratio at the three sizes, smallest first. It is the median over the seeds and
machines, without making the input. The sizes are 10,000, 100,000 and 1,000,000 keys for sorts,
10,000, 300,000 and 10,000,000 keys or numbers for histograms and sums, 32, 128 and 384 rows, and 5,
40 and 320 bodies.

| Work | Input | Rust, overflow checked | Blood | Baseline | Quick | O3 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Heap sort | random | 0.99, 1.01, 1.02 | 0.96, 0.99, 0.93 | 31, 26, 16 | 3.90, 3.16, 2.18 | 1.54, 1.44, 1.28 |
| Heap sort | sixteen values | 1.01, 0.99, 1.00 | 0.94, 0.99, 0.99 | 32, 29, 28 | 3.93, 3.23, 3.03 | 1.51, 1.53, 1.53 |
| Heap sort | nearly rising | 1.00, 0.92, 1.00 | 0.99, 0.91, 0.98 | 35, 30, 28 | 3.84, 3.05, 2.83 | 1.56, 1.45, 1.50 |
| Heap sort | rising | 1.00, 0.89, 0.99 | 0.98, 0.88, 0.98 | 35, 29, 31 | 3.86, 2.99, 3.17 | 1.57, 1.38, 1.57 |
| Heap sort | falling | 0.99, 0.98, 0.99 | 0.95, 0.97, 0.97 | 31, 31, 29 | 3.62, 3.28, 3.04 | 1.45, 1.50, 1.52 |
| Library's sort | random | 1.01, 1.01, 1.01 | 0.61, 0.84, 0.64 | 127, 101, 95 | 8.38, 6.89, 6.75 | 2.18, 1.94, 1.97 |
| Library's sort | sixteen values | 1.00, 1.01, 1.00 | 2.70, 1.34, 1.34 | 80, 76, 72 | 6.59, 5.97, 5.91 | 2.10, 1.91, 1.86 |
| Library's sort | nearly rising | 1.00, 1.01, 1.01 | 0.73, 0.81, 0.78 | 112, 99, 89 | 8.57, 7.92, 7.67 | 2.20, 2.09, 2.01 |
| Library's sort | rising | 1.00, 1.00, 0.99 | 2.03, 2.02, 2.01 | 70, 72, 70 | 4.01, 3.92, 3.81 | 2.10, 2.12, 2.08 |
| Library's sort | falling | 1.00, 1.00, 1.00 | 2.32, 2.22, 2.15 | 72, 68, 63 | 4.88, 4.62, 4.41 | 2.09, 1.89, 1.80 |
| Histogram of 256 | even | 1.32, 1.31, 1.28 | 1.33, 1.30, 1.29 | 51, 49, 49 | 4.49, 4.70, 4.66 | 1.32, 1.33, 1.64 |
| Histogram of 256 | skewed | 1.22, 1.14, 1.14 | 1.24, 1.15, 1.14 | 46, 41, 40 | 4.37, 4.00, 4.18 | 1.29, 1.22, 1.47 |
| Histogram of 256 | runs of one key | 1.00, 0.99, 1.01 | 1.01, 1.00, 1.00 | 9, 9, 9 | 2.83, 2.82, 2.87 | 1.02, 1.01, 1.03 |
| Histogram of 2^20 | even | 1.02, 1.34, 1.27 | 1.01, 1.35, 1.24 | 20, 38, 37 | 2.74, 7.71, 7.62 | 1.02, 1.58, 1.66 |
| Histogram of 2^20 | skewed | 1.05, 1.26, 1.32 | 1.04, 1.29, 1.35 | 25, 35, 33 | 3.22, 7.34, 6.72 | 1.05, 1.54, 1.67 |
| Histogram of 2^20 | runs of one key | 0.99, 1.01, 1.01 | 1.02, 0.99, 1.01 | 8, 9, 7 | 2.83, 3.08, 2.60 | 1.01, 0.97, 1.06 |
| Sum and squares | whole | 1.00, 1.00, 1.01 | 1.00, 1.00, 1.00 | 19, 19, 19 | 1.00, 1.00, 1.07 | 1.01, 1.01, 1.06 |
| Sum and squares | wide | 1.00, 1.00, 1.00 | 1.01, 0.99, 1.00 | 19, 19, 19 | 1.00, 0.98, 1.06 | 1.00, 1.01, 1.08 |
| Sum and squares | tiny | 1.00, 1.00, 1.00 | 1.00, 1.00, 1.00 | 19, 20, 19 | 1.00, 1.00, 1.08 | 1.00, 1.00, 1.08 |
| Matrix product | 0 to 1 | 1.01, 1.01, 0.99 | 0.99, 1.02, 0.99 | 81, 132, 138 | 5.93, 9.80, 10.01 | 1.82, 1.90, 1.75 |
| n-body | 0 to 1 | 1.00, 1.00, 0.98 | 1.00, 1.00, 1.00 | 49, 68, 66 | 1.49, 1.91, 1.82 | 0.99, 1.06, 1.04 |

The heap sort is written out in the source, so it compares compilers. The library's sort is each
language's own `sort_unstable`, so it compares libraries too. The fifteen workloads used a compiler
one day older, which isn't the reason for their 0.99 in the heap sort: on an M2 Max the programs of
both compilers run the same number of instructions within 0.1%, 1.2 times Rust's at 10,000 and at
4,000,000 keys.

Blood and Rattle stop at an overflow, and so does the second Rust build. In the histograms that
build takes up to 1.34 times the time of the first, and Blood's ratios are within 0.04 of its. So
the check is probably the reason for Blood's loss there, and for part of O3's.

## Making the input

| Work | Input | Share of making in Rust's time | O3, the work alone | O3, with making |
| --- | --- | ---: | ---: | ---: |
| Library's sort | random | 13 to 18% | 1.94 to 2.18 | 1.71 to 1.92 |
| Library's sort | sixteen values | 42 to 43% | 1.86 to 2.10 | 1.31 to 1.53 |
| Library's sort | rising | 88% | 2.08 to 2.12 | 0.83 to 0.98 |
| Histogram of 256 | even | 82 to 84% | 1.32 to 1.64 | 1.03 to 1.41 |
| Sum and squares | whole | 65 to 71% | 1.01 to 1.06 | 0.99 to 1.19 |

"With making" is one input made and used once. The report has it for every program and case whose
input takes Rust at least 20 µs to make.

## Variability and outliers

- An input's twelve runs in one program typically lie 36 to 48% apart, so one run says little.
- 847 of 27,216 runs, or 3%, are more than five times the usual distance from their median, and more
  than 5%. Of these, 835 are slow and 12 are fast.
- They come together: 128 of machine b's 568 were in its first round, and 119 of machine a's 279 in
  its tenth and eleventh, at a load within the limit.
- The farthest took 33 times its median, and the next 6 times. No run was left out for its time, and
  the results are medians, which a few such runs hardly move.
- One round on each machine ended at a load above 3 (4.7 and 4.9). Both were left out.

## Limits

- **Machines:** two virtual M1s with 3 cores and macOS 26.7.3, which count no cycles. On an M2 Max
  the six programs agreed on all inputs too, but it was too busy to time them.
- **Compilers:** rustc 1.100.1, Blood 0.0.25 (`--release --opt 3 --lto thin`), and Rattle's
  `rattle-host` 2b689c7e3732, built from the `rattle/` tree 65e78334c098. Each machine built that compiler
  and the programs itself, and got the same files, byte for byte. O3 left no function to the
  baseline. Quick's notes name four that it left, all in `core`, and they
  [don't list everything](../fallback/README.md). The builds are unproved.
- **Clock:** Rattle's `Instant` counts whole microseconds on a Mac. So the smaller inputs are used
  many times within one reading, up to 80,000 steps for 5 bodies. That keeps them in the caches,
  which is part of what the size changes.
- **Seeds:** three, on generated inputs. Other generators or real data may behave differently.
