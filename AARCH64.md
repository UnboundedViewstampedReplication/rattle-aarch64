# Rattle on AArch64 Linux

This independent source preview adds a native Linux AArch64 compiler and target to the [original Rattle release](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56). Rattle emits AArch64 instructions and links a Linux ELF executable. The AArch64 backend uses Rattle's own assembler and linker. Apple Silicon users need an AArch64 Linux environment to run the output.

## What was checked

Run this from the repository root with Python 3 and a checkout that preserves symlinks.

```sh
python3 check-aarch64.py
```

The preview passed these checks on 22 December 2026.

| Check | Result | What it checks |
| --- | --- | --- |
| [Address bounds](rattle/compiler/backend/aarch64/proofs/addresses.py) | 11 crates | The generated copies of the shared proofs match the generator and its recorded inputs. |
| [System call table](rattle/compiler/backend/aarch64/runtime/tests/rows.py) | 301 entries | Regenerating the specification from the implementation gives the same file byte for byte. |
| [Runtime](rattle/compiler/backend/aarch64/runtime/tests/spec_lint.py) | 99 comparisons | Instruction sequences and constants match their descriptions. |

These are source consistency checks. The table comparison does not establish that all 301 system calls have proofs. Earlier development builds compiled Rattle on AArch64 Linux and produced matching compiler binaries at bootstrap stages 4 and 5. The full bootstrap, native execution tests and proof suite have **not** been repeated on this release commit. No binary is distributed.

## Compare the recorded instruction bytes with LLVM

The [hardware recorder and samples](rattle/compiler/backend/aarch64/model/tests/vectors/) include initial and final register and memory states, instruction words and fault cases. With Clang, LLD and llvm-objcopy on your path, run this optional check from the root.

```sh
python3 check-aarch64.py --llvm
```

All **281 recorded instruction words** matched after assembling and linking the sample instructions with LLVM. Linking resolves the page-relative address in `adrp`. This comparison uses saved recordings and checks only the encoding. It does not execute the instructions or validate the model's predicted state. The preview check used `--linker /path/to/rust-lld`, the LLD bundled with Rust, in place of `ld.lld`.

To collect fresh integer samples in an isolated AArch64 Linux environment with GCC, static libc and binutils, use the recorder. It executes generated instructions, including intentional fault cases. The following command writes to a new temporary directory and leaves the saved samples alone.

```sh
work=$(mktemp -d)
WORK="$work" OUT="$work/vectors" rattle/compiler/backend/aarch64/model/tests/vectors/run.sh --only integer --count 200 --no-sample
```

## What the proof covers

A program proof checks the contract against MIR, Rattle's intermediate representation. The [AArch64 backend](rattle/compiler/backend/aarch64/) includes separate proof targets for the assembler, generator, linker, runtime, processor and Linux model. The [final theorem](rattle/compiler/backend/aarch64/theory/final/README.md) is conditional. The compiler still needs to show that the actual linked image satisfies its premises, including `Unproved` and `TableRuntime`. **This preview gives no end-to-end guarantee for an AArch64 executable.**

The model assumes stronger memory ordering than real AArch64 permits. In particular it cannot justify general shared-memory concurrency. Some translated Linux calls and foreign code fall outside the proof. The development generator and optimized paths have different coverage from the baseline. This is research software. Use an isolated environment and trusted inputs.

## Compare encodings without building the Rattle compiler

On native AArch64 Linux with rustup, GNU binutils, a C toolchain, Bash 4.4 or newer and GNU command line tools, start at the repository root. This builds AnTT and uses the [encoding test](rattle/compiler/backend/aarch64/assembler/tests/encoding/check.sh) to compare 280 examples with GNU binutils and check that 30 invalid forms produce no bytes.

```sh
(cd antt && cargo build --release --locked -p antt)
ANTT="$PWD/antt/target/release/antt" rattle/compiler/backend/aarch64/assembler/tests/encoding/check.sh
```

## Build the compiler and run hello

Use a fresh checkout on AArch64 Linux with 4 KiB pages and ARMv8.1-A LSE atomics. The bootstrap checks the page size. Keep the sibling directories together in a path without spaces. Install rustup, GNU coreutils, binutils, GCC, Python 3 and Bazelisk as `bazel`. Allow network access for dependencies, several hours, at least 32 GiB of RAM and about 100 GB of free disk for the build and tests.

```sh
set -e
test "$(uname -m)" = aarch64
test "$(getconf PAGESIZE)" = 4096
grep -qw atomics /proc/cpuinfo
rustup toolchain install nightly-2026-08-15 --profile minimal -c clippy -c rustfmt -t aarch64-unknown-linux-musl
cd rattle
./bootstrap.sh
file build/rattle
bazel run //tests/programs/hello:hello
```

The executable should be AArch64 ELF. The sample prints `hello`. Matching bootstrap stages show that the compiler reproduces itself. They do not prove that the compiler is correct.

## Check the backend proofs

From the same `rattle/` directory, start with the assembler. The second command requests the [broader suite](rattle/compiler/backend/aarch64/BUILD.bazel). Both can take significant time and memory. Use a fresh Bazel output directory and disable any shared caches for a clean run.

```sh
bazel test --run_validations --disk_cache= --define=a64_logic=on //compiler/backend/aarch64/assembler:a64_assembler_test
bazel test --run_validations --disk_cache= --define=a64_logic=on //compiler/backend/aarch64:proved
```

The [port notes](rattle/compiler/backend/aarch64/PORT.md) explain the calling convention and the assumptions behind the model. Some standalone development scripts still default to paths under `/home/dev`. The checks above use the repository layout.

## Origin

Paris Moschovakos developed this port with AI coding assistance. The fork is independent of Anthropic and Open Rattle. It retains the upstream [license](LICENSE), [notices](NOTICE) and third-party credits. The original documentation describes the upstream x86-64 release. For AArch64, use this page.
