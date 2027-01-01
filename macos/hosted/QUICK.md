# Check Quick and O3 on Apple Silicon

Use a trusted native [hosted compiler](ARCHIVE.md) and its matching
`rattle/library` source tree. The baseline bootstrap alone lacks the
`build` command used here. Both Rattle builds explicitly select
`--unproved`. They produce executable code without checking a theorem.

Run from the repository root on Apple Silicon with Python 3.9 or later,
Xcode command line tools, rustc and [Darwin LLD](../README.md). Select
a new output directory in an existing writable parent.

```sh
python3 -B macos/hosted/quick.py "$HOME/rattle-stage0" \
  --library "$PWD/rattle/library" -o "$PWD/hosted-comparison"
```

The driver verifies the compiler's arm64 Mach-O layout and signature.
It builds [hello.rt](../hello.rt) in the CLI's default Quick mode with
one worker and checks the exact output. Each build reads all seven
library crate roots directly from source.

It then uses [llvm/run.py](../llvm/run.py) for the [u32 example](../llvm/example.rt).
Four native executables evaluate the same function.

* Rattle Quick uses the default development generator.
* Rattle O3 compiles the identical application with `-O3 --no-fallback`.
* Clang optimizes the separately [lowered LLVM IR](../llvm/lower.py) at O3.
* Rustc compiles the matching Rust dialect body with `-Copt-level=3`,
  checked arithmetic and abort on panic. Rustc also uses LLVM.

For compatibility with an older hosted CLI, the Rattle commands emit
AArch64 ELF images on the Mac. The driver's [standalone translator](../optimizer/mir_replay.py)
runs the assembly routine from [macos.rt](../../rattle/compiler/cli/src/macos.rt).
LLD links the guest image and Darwin shim. Only native Mach-O executables
run. The driver checks the bytes of `app::main` against each ELF and
rejects identical Quick and O3 ELF images for the numeric example.

The default 17 inputs include 0, 319, 320, both sides of the signed 32 bit
boundary and the maximum u32. Add up to 128 inputs with repeated
`--input NUMBER`. A compiler failure, mismatched result or malformed
program output stops the comparison. The driver retains the inputs,
intermediate files and executables on success. Its `results.json` records
the tested values, outputs, compiler options and diagnostics, tool versions,
and digests. The library digests cover crate root files only. The comparison
is a finite execution check, with no speed or general correctness claim.

A [wider comparison](../../arm64-evidence/quick/README.md) runs 3,658 functions
in Quick, the baseline and rustc, and lists what Quick leaves to the baseline.
