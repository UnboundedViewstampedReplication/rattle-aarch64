# Apple Silicon bootstrap compiler

This experiment uses this repository's [bootstrap CLI](../../rattle/compiler/cli/bootstrap/src/main.rt),
[Linux bootstrap steps](../../rattle/bootstrap/steps.sh) and [Mac assembly writer](../../rattle/compiler/cli/src/macos.rt).
It builds the small compiler that can compile Rattle code without linking the Rust proof engine.
Its output uses the [Mac syscall shim](../../rattle/compiler/backend/aarch64/macos/README.md).
The native compiler is experimental until both halves run successfully on real hardware.

## 1. Prepare the compiler on Linux ARM64

Use a dedicated checkout with symlinks intact and no spaces in the path. Follow the
[Linux setup](../../rattle/compiler/backend/aarch64/BUILDING.md) for a 4 KiB page kernel,
LSE atomics, GNU utilities, Bash 5, Python 3 and the repository's Rust toolchain.
Bazel is unnecessary for these scripts. Budget for a substantial build. Stage 0 uses
up to 4 GiB per concurrent job, and the repository recommends a 32 GiB host.

Run from the repository root with a new destination.

```sh
JOBS=2 bash macos/bootstrap/linux.sh "$HOME/rattle-handoff"
```

By default Cargo builds AnTT and AnTT builds the first compiler. To supply an
existing trusted Linux ARM64 Rattle compiler for that first build, add its absolute
path as the second argument. AnTT still generates the listings and source hashes.
The seed only has to understand the Linux bootstrap steps. Both routes compile a
second copy of the bootstrap CLI from this checkout with the baseline backend.
That copy links the compiler and example for macOS and runs the example on Linux.

Transfer the entire handoff directory to the Mac. It contains two assembly files,
the example source, the standard library interfaces and objects for this compiler,
input digests and a SHA256SUMS manifest. Keep these build products out of Git.
Builds sharing a checkout must run sequentially because source generation uses
`rattle/build`. A trusted local cache of Cargo sources and `rattle/build/cargo`
can speed up subsequent runs. Never reuse stage outputs from another checkout.

## 2. Link and check the compiler on the Mac

Use the same revision, Apple Silicon, Python 3 and Xcode command line tools.
Use only trusted artifacts. The manifest checks consistency. A maliciously replaced
manifest could approve a malicious compiler, so compare its SHA-256 digest with
the one printed on Linux through a trusted channel.

```sh
shasum -a 256 "$HOME/rattle-handoff/SHA256SUMS"
python3 -B macos/bootstrap/mac.py "$HOME/rattle-handoff" "$HOME/rattle-native"
```

The destination must be new. The script runs the Linux-generated example, links
the compiler, and uses that native compiler to compile the same source again.
It checks both programs' exit status and output and requires identical assembly
before installing the compiler and its library.

## 3. Build a program locally

```sh
python3 -B macos/bootstrap/build.py "$HOME/rattle-native" macos/hello.rt -o hello --run
python3 -B macos/bootstrap/build.py "$HOME/rattle-native" macos/hello.crates -o project --run
```

Use a new output file. `--emit-asm` stops before Apple's assembler and linker.
The [manifest format](../cross.py) is shared with the Linux driver. The native
driver compiles each project crate with `interface`, `codegen-interface` and
`object --baseline`. Only `link --unproved` takes `--target aarch64-macos`.
The compiler stays in `bin/rattle-bootstrap` and the matching library in `lib/`.
The Python driver and Apple linker still use files from the checkout.

This subset has no optimizer, proof checking, foreign library support or
single-step `build` command. The sample comparison checks one program.
It proves neither compiler correctness nor general reproducibility.
There is no theorem about the native compiler, shim or Mac executables.

Run `python3 -B macos/bootstrap/test_bootstrap.py` for the fast orchestration
tests. These tests substitute the compiler and linker. Only the two-host build
above tests a real native bootstrap compiler.
