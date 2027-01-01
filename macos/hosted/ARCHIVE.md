# Build a Mac development compiler from local ARM64 inputs

[archive.py](archive.py) adapts a trusted, already built **hosted** Rattle
compiler to Apple Silicon. It extracts the compiler's inner ARM64 program
and replaces the Linux host with Darwin code, including native AnTT bindings.
This is a stage 0 starting point for developers who already have matching
build products. It does not rebuild the compiler from source or add compiler
features missing from the original guest.

Use your own trusted checkout and inputs. The command runs code from these
inputs on your Mac. Get their SHA-256 digests from an independent, trusted
record of the build. A digest supplied alongside an unknown binary cannot
establish who built it.

## Inputs

* A regular, unstripped Linux AArch64 `ET_EXEC` from the project's hosted
  executable linker. It must contain `.rattle.imports`, the inner three-load
  `ET_DYN` and its complete ordered function symbols. The bridge supports
  the executable entry and ARM64 import stub forms in
  [hosted/src](../../rattle/compiler/backend/aarch64/hosted/src/).
* The matching Rust `antt.shims` produced for that compiler. Use the same
  facade, compiler ABI and AnTT sources. Every imported shim name must match.
  Symbol names alone do not prove compatible types or behavior.
* Apple Silicon, Python 3.11+, Xcode command line tools, a working native
  `rustc` and an ARM64 Darwin linker. The default is LLD. Set `RATTLE_LLD`
  as described in [macho.py](../macho.py) if needed. The alternative
  `--linker apple` requires support for fixed segment placement.
* By default, the dated nightly in
  [rust-toolchain.toml](../../antt/rust-toolchain.toml) and the registry
  dependencies in [Cargo.lock](../../antt/Cargo.lock) must be available
  locally. The [native builder](native.py) uses the checkout's AnTT facade,
  verifies resolved registry versions and checksums, and builds an ARM64
  Darwin static library offline with a locked Cargo build. No toolchain or
  dependencies are installed by this script.

## Run

From the repository root, set `LINUX_CLI` and `SHIMS` to your local paths,
and `CLI_SHA256` and `SHIMS_SHA256` to the recorded lowercase digests.
Choose a new output file in an existing directory. Allow space for several
temporary copies of the guest and its assembly, plus Cargo build products.

```sh
python3 -B macos/hosted/archive.py "$LINUX_CLI" "$SHIMS" "$HOME/rattle-stage0" \
  --cli-sha256 "$CLI_SHA256" --shims-sha256 "$SHIMS_SHA256"
```

If you built a compatible native static library separately, supply it with
its own trusted digest. It must be a self-contained ARM64 Darwin `staticlib`
compiled from the same shim source, facade and AnTT implementation. The
command checks the exported shim names with `nm`. You are responsible for
its toolchain, dependencies, layout and provenance. This route skips Cargo
and still needs `rustc` for the standalone Mac assembly writer.

```sh
python3 -B macos/hosted/archive.py "$LINUX_CLI" "$SHIMS" "$HOME/rattle-stage0" \
  --cli-sha256 "$CLI_SHA256" --shims-sha256 "$SHIMS_SHA256" \
  --staticlib "$HOST_LIBRARY" --staticlib-sha256 "$HOST_LIBRARY_SHA256"
```

## Verification boundary

The command works from private copies of the supplied inputs. It checks
the ELF layout, the hosted entry and every guest stub's distance to its
import. The [standalone translator](../optimizer/mir_replay.py) compiles
the assembly routine from [macos.rt](../../rattle/compiler/cli/src/macos.rt)
with Rust after omitting two Rattle annotations and the CLI file wrapper.
The Linux executable itself is never launched. The Darwin linker keeps the
original import distances and uses the existing runtime and ABI adapters.

Before running the Mac executable the driver verifies its ad hoc signature,
segment addresses and permissions, the hosted entry and slot instruction
forms, the guest read-only and initialized writable bytes, and all guest
text bytes including the expected branches replacing system calls. A
successful run requires full CLI help and generation of a fresh
`core.interface` with a valid header. The driver checks the signature and
file digest again, then publishes only the new executable and prints a JSON
summary. Preserve the summary with the input records if you repeat the build.

Ad hoc signing provides no publisher identity or notarization. This check
covers one frontend operation. It establishes no theorem, proof check,
complete standard library build or byte reproducibility across environments.
An older guest may support Linux ELF output only. The assembly writer used
to build the compiler does not change the targets its CLI accepts.

Run `python3 -B macos/hosted/test_archive.py -v` for independent fixtures.
The Apple Silicon test compiles a Rust control library, assembles and signs
a small synthetic ARM64 guest and checks its exit status. It also checks
that altered data, text and imports are rejected. No archived compiler,
AnTT build or private digest is required for these tests.

## Prepare a local developer prefix

[developer.py](developer.py) adapts the signed hosted CLI to the development
tools in this checkout. Use the **Mac** `cli_sha256` returned by a successful
archive build and a new private prefix. This is separate from the bootstrap
and distribution workflows.

```sh
python3 -B macos/hosted/developer.py "$HOME/rattle-stage0" "$HOME/rattle-dev" \
  --cli-sha256 "$MAC_CLI_SHA256" --checks
```

The command verifies the compiler's signature, digest and full help output.
It copies the seven library crates from this checkout, checks their declared
dependencies, and builds all 21 interface, codegen interface and baseline
object files with the signed compiler. All must report the same revision.
It builds the standalone writer from this checkout with Rust and verifies
the writer's signature and digest after copying. It checks signed programs
from both the single-file and manifest examples and requires a cached build
to reproduce the standalone writer's assembly exactly.

Each signed tool in `bin` has a distinct role.

* `rattle` is the supplied full CLI.
* `elf-to-asm` is the separate assembly writer.
* `rattle-bootstrap` is a development adapter for [build.py](../bootstrap/build.py).
  Its signed launcher contains the absolute tool paths, both tool digests
  and the dispatch code. It starts the original Python interpreter in
  isolated mode, verifies the two tools and passes ordinary commands to the
  full CLI. For `link --unproved --target aarch64-macos`, the full CLI
  writes a temporary ARM64 ELF. The writer emits Mac assembly from it.

Keep the prefix and Python interpreter at their original paths. A relocated
cache copy of the launcher still uses the tools in the original prefix.
Neither the launcher nor the prefix is a self-hosted compiler distribution.
The directory is created before testing because the launcher pins its
location. Only a successful run creates `result.json`, with hashes, the
dependency graph and the `developer_checks` flag. Discard an incomplete
directory after a failure and retry with a new one.

`--checks` runs the existing [developer suite](../checks/developer.py)
against this prefix. It covers incremental builds, watched changes,
interruption, concurrent cache writers, the shared Rust source example
and a guest function comparison. Repeat it or build examples directly.

```sh
python3 -B macos/checks/developer.py "$HOME/rattle-dev"
python3 -B macos/bootstrap/build.py "$HOME/rattle-dev" macos/hello.rt -o hello --run
python3 -B macos/bootstrap/build.py "$HOME/rattle-dev" macos/hello.crates -o project --run
```

These checks concern the supplied hosted compiler and separate writer.
A fresh compiler built entirely from source needs its own results.
