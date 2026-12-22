# The optimizing generator (O3) on AArch64

The twins of the x86-64 crates at the bottom of [`codegen/optimizing`](../../codegen/optimizing). Each has the crate name and the public items of the crate it replaces, so the crates above it compile unchanged. Nothing here is proved: no spec, no proof and no contract, as in [`../baseline`](../baseline). **The overlay lines for these crates are commented out in [`../overlay`](../overlay), and `Config::o3` still gives the baseline generator on AArch64** (`compiler/backend/build/src/config.rt`). Nothing reaches the twins until the last unit switches O3 on.

## The way

Low, the IR after selection, keeps x86-64's operations, conditions and register numbers, with the roles of [PORT.md](../PORT.md): rax is `x9`, rdi is `x0`, and so on. The Mid passes, instruction selection, register allocation, tails and block order run as they are on x86-64. These twins take the bottom, from the frame to the bytes:

| Twin | Replaces | What it does |
|---|---|---|
| [`asm`](asm) (`x64_asm`) | `optimizing/x86/asm` | One function's code as a list of items, with two more items, `Enter` and `Leave`, that make and unmake the frame |
| [`layout`](layout) (`x64_layout`) | `optimizing/x86/layout` | Low to items: the frame (`sp` a multiple of 16, the return address in `x30`), the jumps, the spill slots |
| [`assemble`](assemble) (`x64_assemble`) | `optimizing/x86/assemble` | Items to AArch64 bytes, through the lowering of x86-64 instructions in the emit layer of [`../baseline`](../baseline) |
| [`emit`](emit) (`o3_emit`) | `optimizing/emit` | Runs layout and assemble on one function, and writes the stack check, the symbols and the calls |

The wrapper that lowering writes before the body of shared generic code (`codegen/optimizing/lowering/src/shared/wrapper.rt`) is x86-64 code too. It gets an AArch64 version behind `IS_AARCH64`.

A function that a twin can't write is declined (`o3_emit::Declined`), and the baseline generator compiles it, as for any function that O3 declines.

## Changes to shared crates

All behind `machine_constants::IS_AARCH64`, so that x86-64's output doesn't change. The x86-64 proofs need `IS_AARCH64 ≡ false` for each (see [machine/README.md](../../machine/README.md)):

- `x86/select/src/lib.rt`: `select` sets `spreads_floats` only on x86-64, and `lane_set` is empty on AArch64, so that `expand` spells each lane operation as operations on words until there is a NEON way.
- `passes/src/options.rt`: `Options::usual` turns `vectorizes` and `doubles` off on AArch64.

## Checking

The twins share their crate names with the x86-64 crates. `rattle-check` keeps its stamps and interface files by crate name, so a check of a twin in the shared tree writes over the x86-64 crate's files. Check in a tree of your own, with the twins' overlay lines on in that copy.
