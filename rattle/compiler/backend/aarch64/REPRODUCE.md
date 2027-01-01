# Repeating the claims of the AArch64 port

Each row is one claim, the command that checks it and what the command does not show. The commands run from `rattle/` on an
AArch64 Linux machine with the compiler in `build/rattle` ([BUILDING.md](BUILDING.md)). [PORT.md](PORT.md) says in full what is
proved and what is open.

On 24 December 2026, on a new machine (8 cores, 16 GiB of memory, Amazon Linux 2023), `cat`'s three commands and `twins_test`
passed, each on an earlier commit of that day; the run that held `cat`'s theorem check ended failed on a changed
bootstrap input, after the check had passed. `:proved` with the three `mini` targets (73 of 73) and `apart_test` passed
on new machines, and so did `run.sh` with `final.sh` of the second route, in one run, also on earlier commits.
`bootstrap.sh` has not been run whole on a new machine.

## One program, `cat`

These are three claims, and none of them follows from another.

| Claim | Command | A pass shows | It does not show |
|---|---|---|---|
| **MIR contract.** `cat`'s MIR meets its contract | `bazel test //tests/programs/cat:cat.baseline_test` | the build checked `cat`'s verdict | anything about a file of machine code |
| **Theorem over computed bytes.** Any file for which `IsBuiltFrom` holds of `cat`'s crates meets the claim | `compiler/backend/aarch64/proofs/cat/check.sh /tmp/cat-check` ([how](proofs/cat/README.md#1-the-theorem)) | `check: PASS`: `antt-core` checked the theorem, with no axiom | that some given file satisfies `IsBuiltFrom` |
| **File on disk.** The file that runs is what the driver computes from the pinned MIR | `compiler/backend/aarch64/proofs/cat/verify.sh run FILE`, after `verify.sh write FILE` ([how](proofs/cat/README.md#2-the-file)) | a file that differs in any byte is refused, status 3 | a proof: it compares files. The driver's run is trusted |

## `cat`, end to end: the proved small backend

A second route, apart from the three claims above. The small backend of `bootstrap/`, over AArch64, computes another executable of
`cat`, and the checker computes it too. What may be said of it:

> In our models of Linux and of the arm64 processor, with memory ordered as on x86-64 (TSO), the checker's second
> kernel, which has its own soundness proof, accepts that this cat executable (sha256 `81762d7a…`) keeps cat's contract:
> what it writes is what it read, and it reports success only after copying everything. This rests on those models, on
> the table that names system calls, on cat's contract saying what we mean, on native arithmetic, and on the checker's
> binary and that proof, which is not published and which we have not checked.

What may not be said: that `cat` is proved to finish or to copy anything, that Arm's memory order is covered, that nothing
is trusted, or that the compiler is verified. It is not the file that `rattle build` writes.
[The route's page](../../../bootstrap/aarch64/mini/README.md) says more.

The model keeps total store order as part of the processor, so this sentence does too. The rows on one thread, under
[The backend](#the-backend), are apart from it: nothing ties them to a run of the model of Linux on a file.

| Claim | Command | A pass shows | It does not show |
|---|---|---|---|
| The file | `bootstrap/aarch64/mini/run.sh OUT` | `cat`'s executable is computed into `OUT/cat`, with its sha256, and `check.sh` passes | that the theorems are about this file |
| The modules about `cat` | `bootstrap/aarch64/mini/check.sh OUT3` | `CatBytes` holds the bytes of `cat`'s MIR as this checkout compiles it, and the modules about `cat` check | anything about the file |
| The file meets the claim | `bootstrap/aarch64/mini/final.sh OUT2 OUT`, after `run.sh OUT`; `KERNEL=proved` before it uses the second kernel | `antt-core` accepts that `OUT/cat` meets the claim of `cat`'s verdict, and refuses it with one bit changed, with another `main` and without the first static | more than the specs that the statement names say |
| A second program, `ended` | `bootstrap/aarch64/mini/run.sh OUT ended`, then `bootstrap/aarch64/mini/final.sh OUT2 OUT ended` | `antt-core` accepts that when `main` returns, standard output's session has had one call, a write of the newline, and that the program doesn't panic; the three changed terms are refused | that the byte arrived; the second kernel has not been run for it, and `check.sh` is about `cat` alone |
| The definitions | `bazel test --define=a64_logic=on --define=a64_assembler=on //compiler/backend/aarch64/proofs/mini:mini_test //compiler/backend/aarch64/proofs/mini_proof:mini_proof_test //compiler/backend/aarch64/proofs/mini_cat:mini_cat_test` | the small backend and the theorem that joins it to the claim check | anything about the file: that the pieces are computed is a premise |
| The compiler compiles itself | `bazel test //compiler/cli/verified/tests:compiles_itself_test` | the compiler with verdicts compiles its own sources at all three levels | that it is correct |

Measured on 24 December 2026, on new machines (8 cores, 16 GiB of memory): `final.sh` passed with each kernel, on
commits of that day. Each time 1,511,155 items were checked, `F0.final` rested on no axiom, the words of the statement
were the file (sha256 `81762d7a…`), and the three changed terms were refused. The second kernel's run used a checker
built from the tree; 63,875 of the items that `F0.final` rests on took an answer from native code. For `ended` (file `f7e3272b…`), `final.sh` passed with the main kernel: no axiom, three changed terms refused. The three `mini`
targets passed, a list of 78 theorem tests of the backend passed 78 of 78, and the compiler that this line builds was byte for byte
the one of the last commit landed before it (sha256 `ad251702…`).
`compiles_itself_test` passed on AArch64 in 1697 s. These ran on earlier commits of that day, not all on this one.

## The backend

| Claim | Command | A pass shows | It does not show |
|---|---|---|---|
| The listed proofs check | `bazel test --define=a64_logic=on //compiler/backend/aarch64:proved` | the crates of the suite `:proved` in [`BUILD.bazel`](BUILD.bazel) check | anything about a crate that isn't listed, or about the file that the compiler writes |
| The twin lists agree | `bazel test //compiler/backend/aarch64:twins_test` | no test that counts stands on a crate marked open in [`twins.bzl`](twins.bzl) | any proof |
| One thread needs no assumption about the order of memory | `bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/apart:apart_test` | for one thread, if reads and stores at each byte are coherent, the store-buffer machine has a run with the same loads and final memory (abstract loads, stores, swaps, barriers) | anything about machine code or the model of Linux, or about two threads; `cat`'s sentence keeps TSO |
| The two builders are proved | `bazel build --define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on //compiler/backend/aarch64/baseline_driver/verified:verified //compiler/backend/aarch64/o3_driver/verified:verified`, and `--disk_cache=` to check every layer again | with status 0 a builder has written an executable that is built from the MIR that it read, and what is proved of that program holds of the executable | that the builders' own machine code is right: the ordinary compiler writes it |
| The model's memory serves one thread | `bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/served:served_test` | for one thread doing one-byte loads, stores, swaps and barriers, the model's memory has a run that gives what Arm's execution gives | anything about accesses wider than a byte, about the instructions of a file, or about the steps of the model of Linux; `cat`'s sentence keeps TSO |
| The command line tool's theorems | `bazel test --define=a64_twins=none //compiler/cli:cli_test //compiler/cli/header:file_header_test //compiler/cli/sparse:sparse_file_test` | those three crates' theorems check | anything about the executable |
| The slow first compiler works | in `../antt`: `cargo build --release -p antt`; then `ANTT=$PWD/../antt/target/release/antt bootstrap/backend-aarch64/tests/run.sh tests/programs/hello` | the compiler that only a build from source runs writes a working `hello` | other programs |
| The compiler reproduces itself | `./bootstrap.sh` ([BUILDING.md](BUILDING.md#the-compiler)) | the last two builds are equal byte for byte | that the compiler is correct: no theorem covers it |

## What is open

| Item | State |
|---|---|
| Vector operations in O3 | those that have no proof are declined (`is_declined_vector`), and the baseline generator writes the functions that have one |
| The builders' own machine code | the ordinary compiler writes it. Their theorems cover their MIR |
| The order of memory | the model is total store order, stronger than AArch64's. Several threads are not covered for a real processor. The theorems would not catch a missing barrier: in their machine `ldar` and `stlr` act as `ldr` and `str`, and memory is ordered as on x86-64. Ordering on Arm is checked by reading and tests only, and the litmus runs are weak evidence ([PORT.md](PORT.md#what-the-theorem-assumes-of-the-processor)) |
| Trust in `cat`'s driver | its binary, `run/src/main.rt`, the default view that it is built in, and the tie of its input to the theorem, which nothing in this tree checks ([what stays trusted](proofs/cat/README.md#what-stays-trusted)) |
| What the command line builds | `backend::build` is proved to return bytes that are built from the program, for plain system calls, and the claim is partial ([PORT.md](PORT.md#what-is-proved)). The command line around it and the write to disk are not proved |
| The translated system calls that PORT.md lists as not covered, foreign code, programs over 4 GiB | outside the theorem ([PORT.md](PORT.md#what-is-open)) |
