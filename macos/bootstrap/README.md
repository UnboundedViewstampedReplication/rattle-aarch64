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

A manifest root can be a `.rt` file or a `.rs` file. The `.rs` extension
selects the Rust dialect, so such a file has no `#![dialect(Rust)]`, and no
contracts. It names the crates that it uses in the manifest like any other.

```sh
python3 -B macos/dialect/test_manifest.py "$HOME/rattle-native"
```

This builds a `.rs` program over a `.rt` library and runs it, then requires
a clear refusal and no program for an undeclared dependency, a dependency out
of order, a missing name, a contract in the `.rs` file and a dialect
attribute there.

To compare a `.rs` program of your own with a `rustc` build of it, give the
kit, the crate root and the program's arguments. Keep the crate in a
directory of its own, which is copied for each compiler.

```sh
python3 -B macos/dialect/differential.py "$HOME/rattle-native" path/main.rs -- ARGS
python3 -B macos/dialect/test_differential.py "$HOME/rattle-native"
```

Each program runs in an empty directory with the same arguments and standard
input. The comparison exits with 0 when standard output and exit status
agree, 1 when they differ, 2 when `rustc` refuses the source, so that nothing
was compared, 3 when only Rattle refuses it and 4 for other failures. The
second command gives it a program for each of the first four. Standard error
isn't compared, and agreement on one input proves nothing about others.

`--jobs 4` compiles up to four crates of a project at once. A crate starts
when its dependencies are done. After a failure nothing new starts, the
running crates finish and no program is written. The default is one, since
each compiler needs its own memory.

```sh
python3 -B macos/bootstrap/test_jobs.py "$HOME/rattle-native"
```

This builds a diamond of four crates both ways. It requires the two middle
crates to overlap only with four jobs, the same program bytes from both, and
no program when one of the middle crates has a type error.

## 4. Reuse unchanged crates

Pass `--cache DIR` to keep intermediate files in a private directory outside the
project and compiler installation. Use a separate output directory so new
executables do not become inputs to the next build.

```sh
python3 -B macos/bootstrap/build.py "$HOME/rattle-native" macos/hello.crates \
  --cache "$HOME/Library/Caches/rattle" -o first
python3 -B macos/bootstrap/build.py "$HOME/rattle-native" macos/hello.crates \
  --cache "$HOME/Library/Caches/rattle" -o second
```

A cached build copies the compiler, its 21 library files and the source tree
of each crate into private working storage. Each crate key includes its name,
root path, compiler and library content, compilation options and dependency
keys. Files under a crate root can be read by `include_str!`, so even changes
to a neighboring text file invalidate that crate and its dependents. Place
independent crates in separate directories for finer reuse. A manifest can
select a crate through a directory symlink that resolves within the project.
The cache copies the target files under the manifest's paths. Changing the
target's contents invalidates that crate. Links encountered while scanning
the selected source directory are still rejected.

The interface, codegen interface and baseline object share one cache entry.
Its checksum is checked before reuse. On a miss, the [per-crate lock](PROJECT.md#sharing-a-baseline-store)
allows one writer at a time for that exact key. It checks again before
compiling and publishes the complete set by atomic rename. Interrupted builds can leave
unused work directories. The driver always links again and rejects changed
inputs before publishing the requested output. The cache has no eviction.
Remove it between builds to reclaim space. Use only a trusted cache because
someone able to replace a file can also replace its checksum.

Run `python3 -B macos/bootstrap/test_cache.py` to compare incremental and clean
driver outputs and test races, interruption and recovery with a deterministic
substitute compiler. This test exercises no actual Rattle code.

Run `python3 -B macos/bootstrap/test_bootstrap.py` for the fast orchestration
tests. These tests substitute the compiler and linker. Only the two-host build
above tests a real native bootstrap compiler.

## Continuous integration

The [Linux workflow](../../.github/workflows/mac-bootstrap.yml) exports the
bootstrap and captures generated inputs for the [Mac rebuild](../rebuild/README.md).
The [native checks](../../.github/workflows/mac-native.yml) use the default
branch's Mac driver after a trusted Linux run. The two revisions may differ.
The handoff's SOURCE identifies the compiler revision. The native run identifies
the revision of the driver, linker, gate and tests. The native workflow can also
be dispatched with the Linux run ID while the artifact remains available.
It refuses pull request artifacts and checks the producing repository, workflow,
branch, commit, job result and artifact name. A run without generated source
inputs can test the first compiler but cannot establish a native rebuild.
