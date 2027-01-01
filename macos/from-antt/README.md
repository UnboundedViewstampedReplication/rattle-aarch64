# A first Mac compiler from sources

An Apple Silicon Mac builds a Rattle compiler from the AnTT and reference sources, with no Rattle
compiler to begin with. That compiler then compiles the standard library and a test program, and the
program's output is compared with [test.out](test.out).

```sh
python3 -B macos/from-antt/stage1.py WORK --vendor DIR
```

`WORK` is a new folder. A second run on the same folder goes on where the last one stopped. The
script first checks that the tools, `DIR`, the disk and the memory are there, and says what is
missing.

## What is built from what

| Step | Built by | Result |
|---|---|---|
| AnTT | Cargo, from `antt/` adapted to macOS | `WORK/antt-bin/antt` |
| Stage-1 compiler, an AArch64 Linux image | AnTT, which runs the reference front end and the AArch64 stage-0 backend | `WORK/stage1.elf` |
| The same as a Mac program | [the native writer](../native/README.md), built by Apple's clang | `WORK/stage1` |
| Standard library and `test.rt` | `WORK/stage1`, with the baseline generator | `WORK/libraries` |

It does what `bootstrap.sh` does up to stage 1, in one script instead of the shell scripts, which
need GNU tools.

## Before it starts

- macOS 26 or newer on Apple Silicon, with Apple's command line tools.
- Rust and Cargo (tried with 1.100.1), Python 3 (tried with 3.15), Git, and this repository as a Git
  checkout: the tracked files are what is copied into `WORK`.
- `DIR`, the crates that AnTT needs, which this downloads once:
  `cargo vendor --locked --manifest-path antt/Cargo.toml DIR`. The script downloads nothing.
- 10 GiB of free disk and 14 GiB of available memory.

## Measured

On macOS 27.3 on an M2 Max that was running other work at the same time, one run from a new folder
with 4 jobs:

| Wall | CPU | Largest process | Together, at most | Disk in `WORK` |
|---|---|---|---|---|
| 3 h 16 min | 9.1 h | 8.53 GiB | 11.77 GiB | 6.75 GiB |

The compiler is 119 MB. It compiled the libraries and the test program in 11 min of
that wall time, core in 6 min and std in 4.

## What is checked

- The test program exits with 0 and writes what `test.out` has. The same comparison with one byte of
  the expectation changed fails.
- The compiler's signature is verified, and a copy with one byte changed is refused.
- The script lists every executable that it started, and those seen below them in samples taken
  twice a second, and fails if a Rattle tool from outside `WORK` is among them. A process shorter
  than the sampling can be missed.
- `python3 -B macos/from-antt/linker_test.py WORK`, after a run: the linker takes a section as large
  as its batches or larger, filled with zeros, and refuses a smaller one.
- `python3 -B macos/from-antt/test_stage1.py` checks what needs no build.

## Limits

- No proof covers this compiler. The AArch64 stage-0 backend is unproved, unlike the x86-64 one.
- It is a first-stage compiler with no prover and no optimizer, not the compiler of a release. The
  later stages aren't built here.
- 11 of the compiler's functions aren't compiled: floating-point square root, rounding and fused
  multiply-add, a cast to `u128`, and the interpreter's float remainder and rounding to nearest, all in
  the list that `bootstrap/uncompiled` allows. Each is a single breakpoint instruction, so a compiler
  that reached one would stop rather than compute something wrong. This run reaches none.
- macOS's `awk` refuses one expression of `types.awk`, so the script runs a copy with that
  expression in parentheses.
- The compiler makes only the system calls that the Mac runtime translates. The runs here needed no
  other; a step that did would stop with exit status 125 and name the call.

## What is trusted

AnTT and the Rust toolchain that builds it, the reference front end, the AArch64 stage-0 backend,
this script, Apple's clang and `codesign`, and the native writer with its runtime.

## A change to the linker

macOS loads segments at multiples of 16 KiB, and the AArch64 backend's linker put them at multiples
of 4 KiB. So the script gives the code and constant sections more room than their items fill, and
`bootstrap/backend-aarch64/src/Linker.antt` now fills the rest with zeros where it used to require
that the items end where the section ends. Where the old linker accepts, the new one writes the same bytes: that
follows from reading the change, and for the compiler's own items in the layout that Linux uses, the
parts that the change touches, the header and the padding, were computed with both and are equal. The
old linker refuses a section that is 4096 bytes larger, and the new one takes it. A whole Linux image
wasn't linked twice.
