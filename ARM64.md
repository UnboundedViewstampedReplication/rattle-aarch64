# Rattle on ARM64 Linux

This independent source preview adds a native Linux AArch64 compiler and target to the [original Rattle release](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56). Rattle emits AArch64 instructions and links a Linux ELF executable with its own assembler and linker. The Linux proof and bootstrap steps below require ARM64 Linux. For Apple Silicon programs and native tools, start with the [Mac guide](macos/README.md). Preview 2 is a source release. See [preview 2 results](RESULTS.md) for executable hashes, checker output and the differences between the tested and published trees.

## The proof about one executable

There is a machine-checked proof that one ARM64 program, a copy of Unix `cat` written in Rattle, keeps its specification: whatever it writes is what it read, and it reports success only after copying everything. Apart from the tools and tables that are trusted ([below](#trusted)), it holds on two conditions: that the descriptions of the ARM64 processor and of Linux are right, and that memory is ordered as on x86-64, which is stricter than what ARM promises. The stricter of the checker's two cores has a soundness proof of its own, which is not published and which we have not checked.

It does **not** say that `cat` finishes or copies anything, that it cannot crash, or that the compiler is correct: the compiler only makes `cat`'s intermediate program, and a small code generator written for this proof, computed inside the checker, writes the executable.

This proof about `cat` is one of its own. For other programs, [PORT.md](rattle/compiler/backend/aarch64/PORT.md#what-is-proved) has what is proved: `build`, which the command line calls, returns bytes that are built from the crates that it was given (`proofs/build:backend_test`), at every level, `-O3` included, for programs whose [system calls](rattle/compiler/backend/aarch64/PORT.md#system-calls-outside-the-theorem) are all covered. That claim is partial: it speaks of what a run that ends did, so a run that hangs or overflows the stack meets it. It is about the bytes that `build` returns; the command line around them and the write to disk (`disk.rt`) are read, not proved, and no theorem covers the compiler's own executable. The baseline and O3 builders, programs that read MIR, are proved as whole programs. The proofs read the AArch64 proof view, and the command line is built in the default one, whose `codegen` compiles x86-64's `compare.rt` and `linked.rt`; they differ from the proved files in proof clauses only (`twins_test`). Of an ARM64 verdict, the command line says that no theorem covers the executable only when the program reaches a system call that the theorem leaves out, or calls foreign code.

A second theorem, by [another route](rattle/compiler/backend/aarch64/proofs/cat/README.md), says more about crashes and less about the file. `meets_when_built`, applied to `cat`: any bytes for which `IsBuiltFrom` holds of `cat`'s 14 crates meet `cat`'s claim on the modelled Linux, so such a file does not panic or fault; it may stop with `SIGTRAP` for lack of stack or memory. No proof shows that a given file satisfies `IsBuiltFrom`: `proofs/cat/verify.sh` writes the file that the unproved driver computes and compares bytes.

## Check the sources without building

From the repository root, with Python 3 and a checkout that keeps symlinks.

```sh
python3 check-arm64.py
```

It checks that generated copies of shared proofs, the system call table and the runtime's instruction constants agree with their sources. It also compares the numbers of system calls with those of the [pinned Linux 7.0 headers](arm64-evidence/syscalls/README.md). These are consistency checks, not proofs. With Clang, LLD and llvm-objcopy, `python3 check-arm64.py --llvm` also compares the recorded instruction words with LLVM.

## Build the compiler and run hello

Use a fresh checkout on ARM64 Linux with 4 KiB pages and ARMv8.1-A LSE atomics, in a path without spaces. Install rustup, GNU coreutils, binutils, GCC, Python 3 and Bazelisk as `bazel`. Allow network access for dependencies, several hours, at least 32 GiB of memory and about 100 GB of disk for the build and tests.

```sh
rustup toolchain install nightly-2026-08-15 --profile minimal -c clippy -c rustfmt -t aarch64-unknown-linux-musl
cd rattle
./bootstrap.sh
bazel run //tests/programs/hello:hello
```

Matching bootstrap stages show that the compiler reproduces itself. They do not prove that it is correct.

## Repeat the cat proof and the other checks

From `rattle/`, with the compiler built. `OUT`, `OUT2`, `OUT3` are new folders.

```sh
bootstrap/aarch64/mini/run.sh OUT                          # computes OUT/cat and checks the proofs about it
bootstrap/aarch64/mini/final.sh OUT2 OUT                   # default checker core: accepts the file, refuses altered ones
KERNEL=proved bootstrap/aarch64/mini/final.sh OUT3 OUT     # the stricter core; its soundness proof is unpublished and unchecked by us
bazel test --define=a64_logic=on //compiler/backend/aarch64:proved
```

[REPRODUCE.md](rattle/compiler/backend/aarch64/REPRODUCE.md) lists each claim with its command and what it does not show. [PORT.md](rattle/compiler/backend/aarch64/PORT.md) says what is proved and what is open.

The [Linux verification ledger](arm64-evidence/ow/README.md) lists the
conditional process proofs, 4 KiB and 64 KiB kernel experiments and the
remaining production gaps. Run `python3 -IB arm64-evidence/ow/status.py`
to check the recorded evidence offline.

The [launch check](arm64-evidence/launch/README.md) stops the archived
`cat` at its first instruction on a real kernel and proves that this state
meets the launch condition of the process theorem.

The [load check](arm64-evidence/dr/README.md) proves, for every valid launch
of a file with the compiler's ELF header, that the process first runs the
instruction at the file's entry, with the file's bytes and rights in memory
and a stack that can't be run.

The [contract check](arm64-evidence/dr/contract/README.md) joins the
postcondition of a source file's entry function to the bytes of its ARM64
file in one theorem, for programs that take no input. The
[six cases](arm64-evidence/dr/cases/README.md) use it for arithmetic,
branches, a helper and a local variable, and compare the proved exit bytes
with real runs.
The [helper check](arm64-evidence/dr/larger/README.md) does so for a call
through each arm of a helper with two inputs, and proves the helper's own
contract for all inputs.

The [long loop](arm64-evidence/loop/README.md) counts 2⁶⁴ − 1 rounds. Its
termination argument and the process theorem show, without running it, that
no fair run of its ARM64 file goes on forever, and that it exits with 255,
or stops for lack of room for its stack.

The [refusal check](arm64-evidence/dr/bundle/README.md) joins a source, its
ARM64 file and the proof in a bundle that is checked again before it runs. It
shows that false claims, stale versions, bad rights and damaged files are
refused, and proves 14 cases of what instructions may do.

The [nested calls](arm64-evidence/calls/README.md) are four functions that
the compiler wrote. For all arguments and load addresses, the A64 model
returns the right result from their real `bl` instructions within 544 bytes
of stack.

The [Darwin instruction map](arm64-evidence/darwin-subset/README.md) compares
the 26 instructions of the ARM64 model in wcygan/rattle with the A64 model.
Both give the same words, and the same steps under stated conditions. In
both, decoding an instruction's word gives the instruction back, for all
operands. The map lists the widths, flags and instructions that those 26
leave out.

The [common comparison set](arm64-evidence/common/README.md) holds 469 of
upstream's test programs with what each one does on x86-64 Linux, so that
ports can be compared on the same programs.

## Limits

The code that the development generator writes is proved (`proofs/flat:flat_test`). The optimiser declines an operation that has no proof yet, and the baseline generator writes that function. For one thread and one-byte accesses the memory of the Linux model is shown to serve what ARM allows; this is not yet joined to the `cat` proof. The production proof does not cover general weakly ordered multithreaded executions. The model of Linux has 4 KiB pages only. In the part about the order of memory, the fetching of instructions is assumed, not proved. Some Linux system calls that are translated, foreign code and programs over 4 GiB are outside the proofs. This is research software. Use an isolated environment and trusted inputs.

## Trusted

The evaluator that computes `cat`'s bytes, the script that assembles the file and the writing to disk; the descriptions of the processor and of Linux, the table that names system calls, and that `cat`'s specification says what is meant; the checker's program and the arithmetic it does in ordinary code, and for the stricter core a soundness proof that is not published and that we have not checked.

## Changed files and licence

Files of the upstream release that this port changes carry a line saying so. These have no comment syntax and are listed here instead:

- `rattle/tools/frames/README.md`
- `rattle/tools/profile/README.md`
- `rattle/tools/profile/counting.patch`
- `rattle/tools/tracer/README.md`
- `rattle/README.md` (says so in its first lines)

The upstream [license](LICENSE), [notices](NOTICE) and third-party credits are kept. The licences needed to distribute a compiled binary are collected by `rattle/bootstrap/notices.sh`, which needs network access.

## Origin

Paris Moschovakos developed this port with AI coding assistance. The fork is independent of Anthropic and Open Rattle. The original documentation describes the upstream x86-64 release. For ARM64, use this page.
