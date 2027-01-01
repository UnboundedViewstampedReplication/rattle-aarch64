# Where toy faults are caught

A fault can be caught by the compiler, by the proof, by a check at run time, or
not at all. [check.py](check.py) finds out which for 14 toy programs, in Rattle
and in Rust. Each has a [faulty](faulty) version and a [repaired](repaired) one
that differs in one place. `diff -r macos/faults/faulty macos/faults/repaired`
shows all the faults.

Run from the repository root on Apple Silicon with macOS 26 or newer,
the Xcode command line tools, rustc and the [Homebrew kit](../package/dev/README.md#hosted-compiler).
The first compatible formula is [0.3.2](https://github.com/parasxos/homebrew-tap/blob/c15f8860fa5a0c0d3efc823d4cb10d2a957d8baa/Formula/rattle-arm64.rb).
It reads project proof files and emits code from the MIR that was checked.

Check the installed driver if you unpacked a kit by hand. The 0.3.0
driver lacks both `proof.verify(..., projects=...)` and `build.EMITTER`.
The 0.3.1 driver has the emitter but lacks the project argument.
The checker tests both capabilities before compiling. The compiler source
revision alone cannot tell you which driver is installed.

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
python3 -B macos/faults/test_faults.py
"$kit/tools/python3" -B macos/faults/check.py "$kit" "$PWD/faults"
```

For a single case, append `--only add` to the last command and use a
fresh output directory. This still proves the core library, checks the
faulty addition and runs the repaired program.

## Results

| Fault | Plain Rattle | Rattle's Rust dialect | The dialect, promising no panic | rustc, debug | rustc, release |
|---|---|---|---|---|---|
| **Arithmetic** | | | | | |
| [add](faulty/add.rs): a sum over 255 in a `u8` | proof | run time | proof | run time | **not caught** |
| [divide](faulty/divide.rs): by zero | proof | run time | proof | run time | run time |
| [shift](faulty/shift.rs): a `u8` by 9 | proof | run time | proof | run time | **not caught** |
| [narrow](faulty/narrow.rs): 300 `as u8` | proof | **not caught** | **not caught** | **not caught** | **not caught** |
| [constant](faulty/constant.rs): a constant over 255 | compiler | compiler | compiler | compiler | compiler |
| **Indexing** | | | | | |
| [index](faulty/index.rs): one past a slice's end | proof | run time | proof | run time | run time |
| [range](faulty/range.rs): the same with a range | proof | run time | proof | run time | run time |
| [literal](faulty/literal.rs): `items[3]` of three | proof | run time | proof | compiler | compiler |
| **Missing values** | | | | | |
| [unwrap](faulty/unwrap.rs): of a `None` | run time | run time | proof | run time | run time |
| [arm](faulty/arm.rs): a `match` with no `None` | compiler | compiler | compiler | compiler | compiler |
| **Lifetimes** | | | | | |
| [scope](faulty/scope.rs): a borrow outlives its variable | compiler | compiler | compiler | compiler | compiler |
| [moved](faulty/moved.rs): a value is used after its move | compiler | compiler | compiler | compiler | compiler |
| [changed](faulty/changed.rs): a variable changes while it is lent | compiler | compiler | compiler | compiler | compiler |
| [dangling](faulty/dangling.rs): the same as `scope`, by a raw pointer | [proof](#the-raw-pointer) | [proof](#the-raw-pointer) | [proof](#the-raw-pointer) | **not caught** | **not caught** |

* **Plain Rattle** is a `.rt` file with no contract. Its operators have no checks
  at run time, and the proof has to show that each is safe. `unwrap` may panic
  unless the crate says `#![never_panics]`. With that line, the proof refuses
  `unwrap` too, and nothing else in this column changes.
* **The dialect** is the same text as a `.rs` file. Its operators check at run
  time and panic. So a proof with no promise accepts the program, and the proved
  executable then stops with `SIGILL` and a message.
* **`narrow` shows what a proof doesn't cover.** In the dialect `as` truncates by
  definition, so 44 is the right answer to the wrong question. A contract would
  have to say what the function should return.

All 14 repaired programs compile, are proved in both dialects with and without
`#![never_panics]`, and return the expected value from every build.

## If you skip the proof

Plain Rattle relies on its proof. With `build --unproved`, nothing is
guaranteed, and these faulty programs ran as follows on this Mac.

| Fault | Quick | `-O3` | `--baseline` |
|---|---|---|---|
| add | 44 | 44 | 44 |
| divide | stops with `SIGTRAP` | 7 | stops with `SIGTRAP` |
| shift | 0 | 0 | 0 |
| narrow | 44 | 44 | 44 |
| index | 99, from behind the slice | 99 | 99 |
| range | 99, from behind the slice | 99 | 99 |
| literal | 0, from behind the array | 0 | 0 |
| dangling | 7 | 0 | 7 |

Quick and the baseline generator put a trap of their own before a division, and
`-O3` doesn't. The dialect's programs, other than `dangling`, behave the same in
all three and after a proof.

## How it is checked

* **The text is the same.** One file is a module of plain Rattle, of the dialect
  and of a Rust program. Only the file's ending and the root around it differ.
* **Every program has its own proof.** The installed driver proves `core` and one
  program. Each other program then gets the driver's own last two commands, for
  its theorem and its verdict, and a signed executable if both accept it.
* **The reason counts too.** A refusal has to name the expected goal or error,
  and a panic has to give the expected message. For example, `add` has to fail
  at `overflow_add-result`, or at `add-allowed` in the dialect.
* **The proof is about the function, not the call.** For `add`, the compiler's
  report has 255 and 1 as its example, though the program adds 200 and 100.
* **Tracing keeps the Mac quiet.** [watch.c](watch.c) sees a signal before macOS
  writes a crash report.

[test_faults.py](test_faults.py) tests the check itself with changed results, and
its rustc half with the real programs. It needs no Rattle compiler.

## The raw pointer

No tactic follows a raw pointer, so without a proof by hand both versions of
`dangling` are refused, with the same message. That alone would say nothing of
the fault. [This proof](proofs/dangling.antt) accepts the repaired version. For
the faulty one, the check moves the step that ends the byte's storage before the
load, as the program does. The proof is then refused at the load, which has to
own the byte that it reads and no longer does. That shows why this proof fails,
and not that there can be no other.

## Recorded run

[results.json](results.json) is one complete run on an Apple M2 Max with macOS
27.3 and rustc 1.100.1, using a 0.3.2 installation that was unpacked by hand and
not installed through Homebrew. It took 80 minutes on a busy machine, 14 of them
for `core`, and 3.7 GiB of disk.

* All 168 unproved Rattle builds and 56 Rust builds gave the tables above.
* Of 92 proofs, 66 were accepted. Each of those has its own verdict and signed
  executable, and all 66 were run.
* The other 26 were refused at the theorem, each for the expected reason, and
  left no program.

## Homebrew compatibility check

On 28 December 2026 the single case `--only add` passed on an M2 Max
running macOS 27.3. The compiler and emitter hashes and the entire
`cases.add` entry matched [results.json](results.json). Both repaired
variants returned 255. The proof rejected the faulty plain addition.
The Rust dialect caught the overflow at run time, or at proof time
with the no-panic promise.

This used the published 0.3.2 formula in an isolated Homebrew prefix,
with `--ignore-dependencies` and an existing Homebrew Python 3.13.3.
It checked the installed driver and emitter. The full 14-case record
above is from the earlier run.

## Limits

* These are 14 small programs. They say where such a fault is caught, not how
  often a tool finds faults in real code.
* The programs use only `core`. The verdicts cover their MIR in the ARM64 Linux
  model, with [the modules that upstream excludes](../package/dev/host/README.md#what-the-proof-checks).
  No theorem covers a Mac executable.
* rustc runs with its default lints. Clippy, Miri and sanitizers may catch more.
* A value that a program returns after undefined behavior, as in the second table
  or for `dangling` in Rust, is only what happened in this run.
