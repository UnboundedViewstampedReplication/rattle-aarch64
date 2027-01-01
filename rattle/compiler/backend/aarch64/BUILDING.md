# Building on AArch64 Linux

The port is experimental. What its proofs cover, and what they don't, is in [PORT.md](PORT.md). [Which part of an executable](PORT.md#what-is-proved) a theorem covers is said there.

On 24 December 2026 this page's commands ran on a new machine (8 cores, 16 GiB of memory, Amazon Linux 2023), with a compiler built
beforehand in place of `build/rattle`: the machine check, the Rust tools and `cat` passed. `apt-get` doesn't exist there, the bootstrap
was stopped while Cargo was still building AnTT, and `:proved` was only analyzed (`bazel build --nobuild`); in other runs that day, on new machines and earlier commits,
`:proved` ran and passed ([claims](REPRODUCE.md)). The two proof tests of `cat`
took 4 to 5 minutes with the results of earlier proofs in Bazel's cache. Figures marked "measured" are from single runs on 12 cores with 31 GiB
of memory and 15 GiB of swap, under Ubuntu 24.04.

## Machine

- AArch64 Linux with 4 KiB pages to build. The programs that the compiler writes also run with 16 and 64 KiB pages.
- ARMv8.1 with LSE atomics. `bootstrap.sh` stops at once on a processor without them, such as a Cortex-A72. The programs
  that the compiler writes need them too, and they check nothing.
- 32 GiB of memory. Less was not tried.
- About 100 GB of free disk for the build and the proofs (an estimate). Measured: the bootstrap's `build/` took 3.6 GB.
- Network access, to fetch the tools, the crates and Bazel's modules.

```sh
test "$(uname -m)" = aarch64 && test "$(getconf PAGESIZE)" = 4096 && grep -qw atomics /proc/cpuinfo && echo ok
```

## Tools

On Ubuntu 24.04 (on another distribution, install the same programs with its own package manager):

```sh
sudo apt-get update
sudo apt-get install -y ca-certificates curl git build-essential python3 gawk xz-utils zip unzip file binutils
curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none
. ~/.cargo/env
rustup toolchain install nightly-2026-08-15 --profile minimal -c clippy -c rustfmt -t aarch64-unknown-linux-musl
```

Install [Bazelisk](https://bazel.build/install/bazelisk) as `bazel`. It fetches the version in `.bazelversion`. The build was tried with
`gawk`, not with `mawk`, and no smaller set of packages was tried.

## The compiler

From `rattle/`, in a checkout that keeps symbolic links, under a path without spaces:

```sh
env -u JOBS -u RATTLE_BACKEND -u RATTLE_MUSL -u X86_MODEL ./bootstrap.sh
```

It ends with `Stages 4 and 5 are equal. The compiler is build/rattle, and no theorem covers it.` and the file's SHA-256. Measured: about
three hours from AnTT, with up to an hour without output. Equal stages show that the compiler reproduces itself, not that it is correct.

Every Bazel target below uses `build/rattle`, so run this first. Run a compiler from a copy, since the next build replaces the file.

A program built with `--unproved` has had none of its proof obligations checked, so a test built that way has to meet each operator's
conditions itself, such as no overflow.

## The proofs

```sh
bazel test --run_validations --disk_cache= --jobs=4 --define=a64_logic=on \
    //compiler/backend/aarch64:proved //compiler/backend/aarch64:twins_test
```

Every listed test is meant to pass. More jobs need more memory. The time from an empty cache has not been measured.

## One program: `cat`

```sh
bazel test //tests/programs/cat:cat.baseline_test
cp bazel-bin/tests/programs/cat/cat.baseline /tmp/cat.baseline
echo hello | /tmp/cat.baseline
bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/cat:a64_cat_test //compiler/backend/aarch64/proofs/codegen:codegen_test
```

The first command proves `cat`'s contract of its MIR and runs the executable. The last checks the driver's theorem: a file that is built from
those crates meets the claim. It says nothing of `/tmp/cat.baseline`: that this file is built from the crates is not shown.
[The check of `cat`](proofs/cat/README.md) applies the theorem to `cat` and writes a file through a proved function.
