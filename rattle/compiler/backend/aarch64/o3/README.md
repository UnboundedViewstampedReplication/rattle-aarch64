# The optimizing generator (O3) on AArch64

The twins of the x86-64 crates at the bottom of [`codegen/optimizing`](../../codegen/optimizing). Each has the crate name and the public items of the crate it replaces, so the crates above it compile unchanged. [`asm`](asm) and [`layout`](layout) are proved (`o3/asm:x64_asm_test`, `aarch64/proofs/o3_layout`). [`emit`](emit) and [`assemble`](assemble) have specs and proofs that aren't complete (`is_open` in `aarch64/twins.bzl`). The wrapper has none. **O3 is on for AArch64**: the twins' overlay lines are on in [`../overlay`](../overlay), and `Config::o3` gives this generator (`compiler/backend/build/src/config.rt`).

## The way

Low, the IR after selection, keeps x86-64's operations, conditions and register numbers, with the roles of [PORT.md](../PORT.md): rax is `x9`, rdi is `x0`, and so on. The Mid passes, instruction selection, register allocation, tails and block order run as they are on x86-64. These twins take the bottom, from the frame to the bytes:

| Twin | Replaces | What it does |
|---|---|---|
| [`asm`](asm) (`x64_asm`) | `optimizing/x86/asm` | One function's code as a list of items, with two more items, `Enter` and `Leave`, that make and unmake the frame |
| [`layout`](layout) (`x64_layout`) | `optimizing/x86/layout` | Low to items: the frame (`sp` a multiple of 16, the return address in `x30`), the jumps, the spill slots |
| [`assemble`](assemble) (`x64_assemble`) | `optimizing/x86/assemble` | Items to AArch64 bytes, through the lowering of x86-64 instructions in [`../lower`](../lower) (`x64_lower`) |
| [`emit`](emit) (`o3_emit`) | `optimizing/emit` | Runs layout and assemble on one function, and writes the stack check, the symbols and the calls |

The wrapper that lowering writes before the body of shared generic code is AArch64's own too. [`lowering`](lowering) is a copy of lowering (`to_mid`) in which `src/shared.rt` and `src/shared/wrapper.rt` are real files and every other source is a link to x86-64's. The wrapper has x86-64's contracts and emits through the virtual assembler. Its assembly can fail, on a jump that doesn't reach or an instruction with no encoding, and then the function is declined (`LargeFrame`). A new source file in x86-64's lowering needs a link here.

A function that a twin can't write is declined (`o3_emit::Declined`), and the baseline generator compiles it, as for any function that O3 declines.

Most declines are not AArch64's. In `core`, functions that x86-64's O3 also declines, for the same reason, stay with the baseline generator: "shared code doesn't cover this use of a generic type or of a witness". The few that only AArch64 declines say "a table has no room, or an instruction has no encoding".

## Changes to shared crates

All behind `machine_constants::IS_AARCH64`, so that x86-64's output doesn't change. The x86-64 proofs need `IS_AARCH64 ≡ false` for each (see [machine/README.md](../../machine/README.md)):

- `x86/select`: the forms of 256 bits are x86-64's alone. `select` sets `spreads_floats` only there, and `vectors/signs.rt` and `vectors/words.rt` leave two forms out.
- `passes/src/options.rt`: `Options::usual` turns `doubles` off, which joins pairs of 128-bit lines into 256-bit ones.

The vectorizer runs as on x86-64, and each operation on lanes of 128 bits is written with Advanced SIMD (`lower/src/lanes.rt`). A prefetch is `prfm`.

## What differs from x86-64

- A NaN that an operation on lanes makes has AArch64's bits.
- The machine code of an `asm fn` is x86-64's, so its body runs in its place, as [TARGET.md](../TARGET.md) says.
- `pdep` and `pext` have no instruction: each is a loop, a turn for each one of the mask.

## Checking

The twins share their crate names with the x86-64 crates. `rattle-check` keeps its stamps and interface files by crate name, so a check of a twin in the shared tree writes over the x86-64 crate's files. Check in a tree of your own, with the twins' overlay lines on in that copy.
