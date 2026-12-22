# machine_constants

The numbers and the two small functions that the linker, the objects and the build take from their machine. This folder is x86-64's. An AArch64 build replaces it with [`../aarch64/machine`](../aarch64/PORT.md), which has the same names and AArch64's values. Code that names a constant here, and not x86-64 itself, runs on both.

The crate is `machine_constants`, and not `machine`, because [`x86/machine`](../x86/machine) is already a crate called `machine` (registers, widths, what instructions name). `bootstrap/steps.sh` names each output by its crate's name, and two crates of one name would write the same files. Its label is `//compiler/backend/machine:machine_constants`, and the overlay in `aarch64/overlay` swaps in the twin.

## What it has

| Name | x86-64 | AArch64 |
|---|---|---|
| `IS_AARCH64` | `false` | `true` |
| `TARGET`, the target of a build that names none | `"x86_64-linux"` | `"aarch64-linux"` |
| `ELF_MACHINE`, an executable's `e_machine` | 62 | 183 |
| `RELATIVE_RELOCATION`, the type of an entry in the list of pointers | 8 (`R_X86_64_RELATIVE`) | 1027 (`R_AARCH64_RELATIVE`) |
| `PAGE_BYTES`, where sections and segments start | 4096 | 4096 (a kernel with larger pages needs another value) |
| `PADDING`, what fills the rest of a section and of a slot of code | `0xcc`, which is `int3` | `0x00`, so four of it are `udf #0` |
| `DIRECT_REACH` | `MAX_OFFSET`, 2 GiB less 1 | 128 MiB |
| `ADDRESS_REACH` | `u64::MAX`, no limit | 2 GiB |
| `trap()`, an instruction that ends with `SIGILL` | `ud2` (`0f 0b`) | `udf #0` (four zero bytes) |
| `jump(from, to)`, how a relinked function leaves a jump behind | `e9` and a 32-bit distance, 5 bytes | `b`, 4 bytes, `0x14000000` and the distance in words |

Why `PADDING` is one byte: on AArch64 a trap that is a word of four different bytes, such as `brk #0`, would have to start on a word. `udf #0` is all zeros, so a run of the byte traps wherever it starts.

`DIRECT_REACH` means different things. On x86-64 it bounds the whole executable, since 32-bit distances reach every address in it. On AArch64 it bounds the code, since a `bl` reaches 128 MiB and an `adrp` reaches whatever is within `ADDRESS_REACH`. The linker's `is_small` says which: x86-64 compares `padded_total` with `DIRECT_REACH`, and AArch64 compares the size of `.text` with `DIRECT_REACH` and `padded_total` with `ADDRESS_REACH`.

The users are `link` (`elf`, `contents`, `section`, `reach`, `relink/image`), `object/src/stubs.rt`, `codegen/src/output.rt` (`trap`) and `build/src/config.rt` (`IS_AARCH64`).

## The stage-0 mounts read the x86 file

`bootstrap/mounts/generate.sh` evaluates `link`'s constants in bash for the stage-0 proofs. A constant of `link` that is `machine_constants::NAME` resolves to the value in this folder, as the proofs need. Its function `known` reads this file's lines of the form `pub const NAME: uN = literal;`, and passes over any it can't compute. So keep each constant that `link` uses a plain literal. `DIRECT_REACH` and `ADDRESS_REACH` are not literals, and `link` takes neither as a constant of its own.

## The veneer

A `bl` reaches 128 MiB. The compiler is about a million lines, and a stage-1 `bootstrap` that stage 0 built from half of that is a 114 MiB file, so the code of an executable may pass that. When it does, `link` lays the executable out a second time with stubs, as it does for x86-64 past 2 GiB:

- `Code::with_stubs` in `object/src/stubs.rt` gives each `Branch26` a veneer after the function: `adrp x16, target`, `add x16, x16, target`, `br x16`. The `b` or `bl` keeps its opcode and gets the distance to its veneer, and the veneer has a `Page21` and a `Low12` relocation to the target. `x16` is a scratch register, as `PORT.md` says. The veneer works for a jump as well as a call, since it leaves `x30` alone.
- Code stays as it is if it has no `Branch26`, if its veneers would be out of the branch's own reach (`DIRECT_REACH`), or if a branch isn't at a word. The link then fails with `TooFar` and the item's name, since `reach::check_batch` counts a `Branch26` that is left as one that doesn't reach.
- An executable of more than 2 GiB fails with `TooLarge`: an `adrp` reaches 4 GiB, but the proofs take half of that.
- Below 128 MiB of code nothing changes: no veneers, and no extra jump.
- Above it, each batch of definitions that has a `Branch26` gets veneers for all its code, so each call costs one more jump. Relinking after an edit takes a whole link, as it does for x86-64 past 2 GiB.

The veneer code is not proved, and the link test `on_aarch64_a_call_goes_through_a_veneer` runs only on AArch64.

## Build levels on AArch64

The baseline and the quick generators emit AArch64 code, each through its twin. So `Config::dev` in `build/src/config.rt` is the quick preset there, as on x86-64, and a function that the quick twin declines goes to the baseline generator. `Config::dev_over_optimized_library` returns `Config::dev`, and `Config::o3` returns `Config::baseline()`. `bootstrap.sh` stage 3 is a dev build, and stages 4 and 5 are baseline builds. `-O3` and `--profile` are accepted, and nothing reads the profile. `bodies::object` reads all the bodies below a crate only when its config has an optimizer, which O3 has on x86-64 and not here, so on AArch64 an O3 build reads what the crate reaches, as a dev build does. With fuel 0 the specializer hands every function to the baseline generator. The O3 generator is never run, although it is built.

## Why x86-64's output doesn't change

No x86-64 compiler has been built and run on this branch, so this is an argument and not a test. For each change:

1. **Values.** Each x86-64 constant here equals the literal that it replaced: 62, 8, 4096 and `0xcc`. `DIRECT_REACH` is `MAX_OFFSET as u64`, and the old test was `padded_total() <= MAX_OFFSET as u64`. `jump` computes `to - from - 5` in 64 bits and writes its low 32 bits after `e9`, which is what `Field::Near.value(from + 1, to)` gave (`to - (from + 1) - 4`, taken modulo 2^32). `trap` is the bytes `0f 0b`, as before.
2. **Dead branches.** Each AArch64 path is behind `IS_AARCH64`, which is the constant `false` here:
   - `Code::with_stubs` is `if IS_AARCH64 { with_veneers } else if takes_stubs { extended } else { clone }`, and the last two are the old body.
   - `reach::check_batch` tests `has_near(r) || (IS_AARCH64 && has_branch(r))`, which is `has_near(r)`.
   - `reach::is_small` is `if IS_AARCH64 { .. } else { padded_total <= DIRECT_REACH }`, and `reach::check` has one added test on `IS_AARCH64 &&` that never fires.
   - The three presets in `build/src/config.rt` start with `if IS_AARCH64 { return Config::baseline() }`.
3. **The CLI.** `bodies::object` took `with_whole` for `Level::O3`. It now also asks `config::of(arguments).optimizer().is_some()`, which is true for every x86-64 O3 config, since `Config::o3` always sets an optimizer.
4. **Renames.** `EM_X86_64`, `R_X86_64_RELATIVE` and `JUMP_OPCODE` in `link` became `EM_MACHINE`, `R_RELATIVE` and a call to `jump`, with the same values and bytes. The link specs are renamed to match.
5. **Scripts.** On an x86-64 host `steps.sh` now exports `RATTLE_BACKEND=x86_64` and `RATTLE_MUSL=x86_64-unknown-linux-musl`. `overlay` and `stage0.sh` treat the first as they treated it unset, and `for-musl.sh` and `build_image` use the second as they used their default.
6. **Dependencies.** `object`, `link`, `codegen` and `build` gained a dependency on this crate, which has no effect on their output.

What the x86-64 proofs would need, since none has been run: `machine_constants` is proved with its constants evaluating to the old values and `trap` non-empty. The `IS_AARCH64` branches in `with_stubs`, `check_batch`, `is_small` and `check` must be discharged by `IS_AARCH64 ≡ false`. The veneer functions are `#[partial]` with `panics_only_if { ⊤ }`, and the prover has to accept calling them from `with_stubs` in a branch that is dead. The renamed constants in `link/specs/TheConstants.antt` and `link/specs/Internal/Elf.antt` need `Rattle.link.types` to generate `elf-format-EM_MACHINE` and `elf-format-R_RELATIVE`.

On AArch64 `rattle-check` passes for this crate's twin, `object`, `link`, `codegen`, `build:backend` and `cli/rattle`.
