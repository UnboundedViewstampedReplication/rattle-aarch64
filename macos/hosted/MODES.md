# Run every mode of the hosted compiler

[modes.py](modes.py) gives the native compiler every combination of its steps
and optimization options. It runs what is approved, checks that everything else
is refused and leaves no file, and compares each function with rustc, also the
ones that a generator leaves to the baseline generator. The [mixed object
check](MIXED.md) covers edits and old objects, which this one doesn't repeat.

Run from the repository root on Apple Silicon with Python 3.11 or later, the
Xcode command line tools and rustc. Use a trusted native [hosted
compiler](ARCHIVE.md) with the library and logic of the same installation, and
a new output directory. A run takes about 30 minutes. With the Homebrew package
that is

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
python3 -B macos/hosted/test_modes.py
python3 -B macos/hosted/modes.py "$kit/bin/rattle-host" \
  --library "$kit/share/rattle/library" --logic "$kit/share/rattle/logic" \
  -o "$PWD/modes"
```

## The combinations

There are four steps, `build`, `object`, `link` and `verdict`. Each is tried
with no level (Quick), `-O3`, `--baseline` or both levels, and with every subset
of eight more options: `--whole-program`, `--no-fallback`, `--fuel 0`,
`--profile`, `--target aarch64-macos`, `--mir`, `--incremental` and
`--unproved`. That makes 4,096 command lines, of which 64 are approved.

| Step | Quick | `-O3` | `--baseline` |
|---|---|---|---|
| `build --unproved`, merged | alone or with `--fuel`, each also with `--incremental` or for the Mac | any of `--whole-program`, `--no-fallback`, `--profile`, for the Mac or not | alone, with `--incremental`, or for the Mac |
| `object`, separate | alone or with `--fuel` | any of `--whole-program`, `--no-fallback`, `--profile` | alone |
| `link --unproved` | for the Mac or not, and no level | refused | refused |
| `verdict`, proved | any of `--fuel`, `--no-fallback`, `--mir` | any of `--whole-program`, `--no-fallback`, `--profile`, `--mir` | alone or with `--mir` |

All others break at least one of these rules, and the refusal has to name one
that they break.

* `-O3` and `--baseline` exclude each other.
* `--whole-program` and `--profile` need `-O3`.
* `--no-fallback` needs `-O3` or a Quick verdict.
* `--fuel` needs Quick, and `link` takes neither a level nor fuel.
* `build` and `link` need `--unproved`, and `object` and `verdict` refuse it.
* Only `build` takes `--incremental`, and not with `-O3`.
* Only `build` and `link` take `--target aarch64-macos`, and not with
  `--incremental`.
* Only `verdict` takes `--mir`.

A refused command gets an input that exists. It has to exit with 1, give the rule
as its reason and leave its output folder empty. An approved one first gets a
missing input, which it has to reach, and is then run for real.

## The programs

[kernels.rs](modes-example/kernels.rs) has 16 functions that are never inlined.
They cover signed and unsigned arithmetic, 128 bit numbers, branches, loops,
floats, slices, sorting, a generic function, `dyn`, strings, aligned storage, a
value over 1 MiB and a call with 260 arguments. Each program prints one line per
function, and each line has to equal rustc's for 17 inputs. Rustc at levels 0
and 3 has to agree with itself first.

* **Merged:** every approved `build`. An incremental one builds an edited
  function first and then the original.
* **Separate:** every approved `object`. Then the application, the kernels and
  the library are linked at each of the 27 mixes of levels. An object above the
  baseline level holds copies of bodies below it, so the 12 mixes that put one
  directly over a baseline object have to be refused.
* **Proved:** every approved `verdict` of [another
  program](modes-example/steps.rt), which has one contract. Its theorem covers a
  `main` that compares 85 answers of rustc and exits with the number of the
  first wrong one. With one answer changed, it has to exit with that number at
  each level. A false contract has to get no theorem, and a verdict without the
  dependency's proof has to be refused.
* **Second tries:** [copies.rt](modes-example/copies.rt) makes the first try of
  O3 fail. `-O3` then has to try again and give a program that works, and
  `-O3 --no-fallback` has to be refused and leave no file.

## Selected and fallback functions

The compiler notes each function that a pass gives up on and leaves to the
baseline generator. Notes alone would miss some, so the check also reads each
function's machine code. The baseline generator starts every function with
`stp x29, x30, [sp, #-16]!` and `mov x29, sp`. Quick and O3 start none of these
functions so. Both sources have to give exactly the functions below.

| Mode | Left to the baseline generator | What the notes say |
|---|---|---|
| Quick | `large` | a variable's type is over 1 MiB |
| `build` and `object` with `--fuel 0` | every function | nothing |
| `verdict` with `--fuel 0` | `large` | nothing |
| O3, also with `--whole-program` | `many` and `spread` | too many words in a call |
| `--baseline` | every function | nothing |

A function that is left this way in a Quick or O3 build doesn't get the code of
the `--baseline` build, since its MIR is optimized first. So each fallback is
compared with rustc in its own right. `--no-fallback` doesn't refuse such a
function. It only refuses a second try of the whole crate.

A generic function has a copy for each type in a Quick build. With `--fuel 1`
all callers share one copy, which the baseline generator compiles, and the
notes say only that it stays shared.

## Recorded run

[modes-results.json](modes-results.json) is one complete run on an Apple M2 Max
with macOS 27.3, using the published 0.3.0 hosted compiler, its library sources
and its logic. It took 26 minutes.

* 4,032 combinations were refused, each for a rule that it breaks, and left no
  file. The other 64 ran.
* 42 programs, 30 of them different files, gave rustc's answers for all 16
  functions and 17 inputs. A program with the bytes of an earlier one was not
  run again. The 12 mixes over a baseline object were refused.
* 13 proved programs, 7 of them different, exited with 0 on the 85 answers. The
  other 13 verdicts wrote the same MIR.
* Notes and machine code gave the functions in the table above in every mode.
* The four second tries worked, and `--no-fallback` refused each.

One program, a Quick application over O3 kernels and a Quick library, had no
room for the stubs. The programs hold the full path of their sources, so
another run gives other digests, except for the proved programs.

## Limits

* No theorem covers an executable here. A verdict's theorem covers its program's
  MIR for aarch64-linux, and the check then translates that ELF file to a Mac
  program as [optimizer](../optimizer/README.md) does.
* The proved program sits on a `core` with an empty prelude, as in the prover's
  own tests, so no verdict here covers the standard library.
* The inputs are finite. Traps, panics, `--image` with foreign code and other
  amounts of fuel are not part of this check. `--watch` has [its own](SESSIONS.md).
* A command that is refused for its options leaves a file that was already at
  its output path as it was. The check only shows that it adds none.
* `verdict --mir` accepts every level and option of a verdict, and always writes
  the same MIR.
* A valid program can be refused with `no room for the stubs after the code`, as
  [explained for mixed objects](MIXED.md#limits). The compiler then leaves the
  ELF file at the output path. This depends on the size of the code, not on the
  mode. The check uses [writer.py](writer.py) for such a program and names it in
  the report. Incremental builds and verdicts write no Mac program themselves
  and use it too.
* O3 can put a wrapper around generic code that callers share, and that wrapper
  starts as the baseline generator's functions do. None of the functions
  compared here has one.
