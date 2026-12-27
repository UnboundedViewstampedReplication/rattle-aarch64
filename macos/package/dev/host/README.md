# Hosted compiler and proof tools

Use the installed `rattle --help` to see the full compiler's commands.
`rattle-mac hello.rt --quick -o hello --run` selects its Quick generator.
The compiler reads the library sources in the same installation. Apple
Command Line Tools or Xcode supplies the SDK, assembler and program linker.

`rattle-mac app.crates --prove -o checked` requires a successful Rattle
verdict on the program MIR. Add `--run` to run a successful build. Use a
fresh output name, trusted sources and an unchanged project while building.
The compiler checks proof inputs. The driver additionally checks the manifest
and crate root bytes across the proof and compilation invocations. It does
not snapshot every imported module or external input.

## What the proof checks

The proof run checks 42 logic libraries from pinned inputs, then checks
contracts, theorems and typing for dependencies in manifest order. The
program theorem and the dependencies feed `verdict --mir`. The library
settings follow the release's `rattle/bazel/proofs.bzl` and the seven
`rattle/library/*/BUILD.bazel` files. Standard library theorems are sliced.
The verdict type checks the part that the program uses. It can reject a
reference that a theorem omits. These 12 upstream modules are excluded from
the general proof claim.

| Crate | Upstream exclusions |
|---|---|
| core | any-outline-unproved, mem-unproved, object-unproved, slice-disjoint-unproved |
| alloc | alloc-unproved, object-unproved, vec-unproved |
| std | error-unproved, object-unproved, rc-object-counts-unproved, string-unproved, sync-arc-object-counts-unproved |

Project crates use the automatic tactic from the release's prover tests.
Unsolved goals stop the build. Projects with custom specifications or
tactics need the compiler's lower level commands. No trial, axiom override,
untracked output or additional unproved module is selected by this driver.

A verdict concerns the ARM64 Linux model used by Rattle. Its Mac target uses
that model and emits assembly separately. Once a verdict succeeds the driver
builds the same sources with `build --unproved --target aarch64-macos`.
The compiler, code generator, assembly, Darwin runtime, linker and resulting
executable remain outside the program MIR theorem. This does not establish
that code generation preserved the verified MIR. The final executable is
published only after the compiler, linker and signature check succeed.

Each normal run uses fresh temporary files. Library proofs can take many
minutes and several GB. There is no shared user cache or downloaded verdict.

## Rebuild the hosted inputs

Start with a trusted [complete generation](../../../hosted/GENERATIONS.md)
and the exact prepared Rattle sources for that generation. Independently
check the generation receipt before using it. The bridge build here uses
Python 3.11+, Apple Silicon, macOS 26 or newer, the Apple SDK, stable
`cargo`, `rustdoc` and `rustc` 1.100.1, the release's locked Cargo vendor
directory and Darwin LLD. Use a fresh staging directory. Set `RATTLE_LLD`
if the linker is outside the normal search path. Installed program builds
on macOS 26 use the Apple linker.

```sh
HOST=macos/package/dev/host
python3 -IB "$HOST/inputs.py" "$STAGE" --sources "$SOURCES" \
    --generation "$GENERATION/generation.json"
python3 -IB "$HOST/compile.py" "$STAGE" --generation "$GENERATION" \
    --receipt-sha256 "$RECEIPT_SHA256" --vendor "$VENDOR"
```

The script verifies the 214-crate generation inventory and uses its generated
AnTT bindings. It builds the standalone checker from the original locked
source and runs passing and failing controls. For the embedded bridge it
adds Darwin executable identification to a temporary copy of AnTT. The
mapped Mach-O commands and UUID must agree with the process executable,
then the key incorporates a SHA-256 digest of the signed file. Any identity
failure retains upstream's per-process fallback. Neither the kernel nor the
proof rules change. Stable Rust uses explicit source path remapping. The
Rust bridge and standalone checker target macOS 13, while the final hosted
CLI and installed developer kit target macOS 26.

The host link checks the generation's joined image, ELF, emitted assembly,
writer identity, imports, syscall stubs, signature and dynamic libraries.
Inputs and toolchain details including Rust flags can change the output hash
between rebuilds. This recipe makes no binary identity claim for a rebuild
with a different toolchain or paths.

Use the developer package's resource builder to stage the binaries,
library, logic and launcher scripts alongside the regular kit. Run the
following against the resulting complete prefix.

```sh
python3 -IB "$HOST/control.py" "$PREFIX"
"$PREFIX/bin/rattle-mac" macos/hello.rt --quick -o quick --run
"$PREFIX/bin/rattle-mac" macos/hello.crates --prove -o checked --run
```

The first command exercises the installed helper with a three-crate test
graph. Its minimal prelude comes from the upstream prover tests. The helper
checks the crate returning zero and a main that calls it, runs the signed
result, then separately rejects a function that promises zero but returns
eight. The final command is the full standard library check.

## Result on Apple Silicon

[The 31-stage receipt](verified.json) records the checked program and
library inputs, linked MIR and negative control for the 0.3.0 compiler.
The public compiler and proof tools ran the stages with independent
library work scheduled in parallel. The project theorem and verdict used
the installed driver's arguments. The resulting MIR was 130,269 bytes.
A deliberately false return contract failed before producing a theorem.
This was a staged run. The ordinary cold command above runs the stages
sequentially and can take longer. The signed program printed
`Hello from ARM64`. It was compiled separately from the same sources.
