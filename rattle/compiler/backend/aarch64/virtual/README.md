# The virtual crate: the AArch64 twin of `x86/assembler/specs`

The generator writes x86-64's instructions (`src/instruction.rt`), and `src/lower.rt` turns each into AArch64's. This crate says what that means, in the module names of `x86/assembler`, so that the x86 proof crates (`codegen/baseline`, `abi/tables`, `runtime`, `link`) can be checked against it through the overlay without a change to their text.

An instruction here is that of `src/instruction.rt`, with the registers that have x86-64's roles. `Is i at from to` says that the image holds `encode i`, which is the bytes of `lower_spec i`, the AArch64 instructions that `lower_instruction` writes for it.

Nothing here has a `sorry`, a hole or an axiom. `check.sh` checks it.

## Checking

From `rattle/`, after `cargo build --release -p antt` in `../antt`, `bootstrap/mounts/generate.sh` and `MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs bootstrap/mounts/generate.sh`:

```sh
AGENT=me CHECK_DIR=/tmp/a64-virtual ANTT_CACHE_DIR=/tmp/a64-cache ANTT=$PWD/../antt/target/release/antt \
    compiler/backend/aarch64/virtual/check.sh
```

`check.sh` is plain `antt check`, with no Bazel (the twins' Bazel mechanism is `aarch64/BAZEL.md`). It writes a scratch folder of links, `$CHECK_DIR` (not committed), with the projects below, and runs antt on them under `nice -n 19`, `-j 4` and the cache `$ANTT_CACHE_DIR`. `NO_CACHE=1` reads and writes no cache, which is the evidence of a finished unit. The folder `build/mounts-proofs` is used where there is one, else `build/mounts`.

| Target | What it checks |
|---|---|
| `types` | `specs/Instructions.antt` and `baseline/refinement/specs/Instructions.antt` are what `gen/generate_types.py` writes from `src/instruction.rt`. `gen/generate_types.py ROOT OUT --install` rewrites them |
| `virtual` (default) | every declaration of this crate, as `Rattle.assembler`, with the generated `types.antt`, over the native `Rattle.a64_assembler` (all of `aarch64/assembler`) |
| `refinement` | `Rattle.x64_refinement` as the overlay gives it, over this crate: the files of `codegen/baseline/refinement`, and in place of the ones of the same path those of `baseline/refinement` (its `lemmas/` map to `specs/Lemmas/`). The libraries of the proofs that name `build/mounts-proofs` (`A64`, `A64Small`, ...) get a copy of their project file that names the crates of the scratch folder, so there is one `Rattle.a64_assembler` This script can't load all its modules (build/mounts holds only the bootstrap's part of the compiler's crates), so it says how many don't load and fails. The check is `bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/x64_refinement:x64_refinement_test` |
| `lowering` | `tests/lowering/check.py`: `lower_spec` against `baseline/tests/lowering/lowering_model.py`, the line by line copy of `lower.rt` that was tested on a core. 6,973 instructions, 17,384 words, GNU assembler on one side and `antt nf` on the other |
| `all` | `types`, `virtual` and `lowering`. Its last line says `not checked here: refinement; run bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/x64_refinement:x64_refinement_test` |

`virtual:src/specs/Lowering.antt` or `refinement:src/specs/Internal/Prologue.antt` check one file and what it imports. The exit status is 0 if no declaration is refused or has a hole, and no list differs.

## What is here

| Folder | What it has |
|---|---|
| `specs/` | The modules of `x86/assembler/specs`, and `Lowering.antt` (new). `Instructions.antt` is generated, `Loaded.antt` re-exports the native one |
| `specs/Lemmas/Running.antt`, `lemmas/` | The lemmas, as `Rattle.assembler.specs.Lemmas.*`, and `Jumps` (new) |
| `gen/generate_types.py` | `Rattle.assembler.types` (the types of `src/instruction.rt`, with `Relative`), and the lists of names |
| `check.sh`, `tests/lowering/check.py` | Above |

## Not done

- `lower_instruction` and its model differ for `Mov32 d (Reg Rsp)`, which `check.py` leaves out.

## The names of x86's, and what they mean here

**The same text** (`Instructions`, `Machine`, `Labels`, `Running`, `Allows`, `Ieee`; `Lemmas.Bytes`, `Lemmas.Encoding`; `Lemmas.Labels` but for the type of a jump). `Machine.antt` is x86-64's text, so `Set` is as it is there (the low byte): `lower_spec (Set c r)` is `cset x16` and `bfi r, x16, #0, #8`, which keeps the upper bits (decision 5), and `lower.rt` writes the same. A call puts its return address in the link register.

**The same names, a different meaning**

| Name | What differs |
|---|---|
| `Encoding.encode`, `relative` | the bytes of `lower_spec i`, four for each AArch64 instruction. An instruction may take none (`Mov r (Reg r)`), where each of x86-64's takes at least one |
| `Encoding.InRange` | `lowered × RattleRange × AllEncode`: `lower_instruction` accepts the instruction (`is_lowered` is its `check`: no `rsp` where AArch64 reads register 31 as zero, a shift of 32 bits by less than 32, a bit field of 1 to 64 bits inside a word), its numbers fit their Rattle types, and each AArch64 instruction of its lowering has a word. It is stronger than x86-64's: a `ShiftImm` by 64 or more has no word. The six `*Wide` instructions, `ClearHighHalves` and `Syscall` are not in the type, so no `Is` of one can be made |
| `Loaded` (all of it) | the module is the native `Rattle.a64_assembler.specs.Loaded`, passed on (`rotate_right` stays here, since `Machine.antt` has `Rorx` use it). `IsUserAddress` is `a < 2 ^ 48` (x86-64's is 2 ^ 47), and `IsLoaded` has `is_aligned : base % 4 ≡ 0` |
| `Loaded.Reaches`, `Arrives`, `Detours`, `linked_bytes`, `IsLoaded` | a `Branch26` reaches 128 MiB, and a branch that doesn't goes to a veneer (`HasVeneer`) whose distance `Detours` gives; a `Page21` reaches 4 GiB (`ArePaged`). A branch and its target are on words. The linker fills a field for the veneer's address, which `aimed` gives |
| `Assembler.Draft.jumps`, `IsValid`, `IsPlaced` | `IsValid` has `whole : length code.bytes % 4 ≡ 0`, which `valid_with_bytes` (and so `valid_with_code`, `valid_with_reference`) takes for what it appends. A jump is a word `JumpWord` that `finish` writes with the encoder (`resolve`), and fails if the label is too far: `IsPlaced` has `is_reached`, which a draft with a far jump can't have |
| `Assembler.JumpsFar address` | the veneer: three words, `adrp x16`, `add x16` and `br x16`, that change no register that a `Core` has |
| `Assembler.RefersToAddress`, `RefersFar`, `RefersToSymbol` | `from_near` holds `RefersNear`: a branch that reaches (`RefersTo`), or for `LoadAddress` the pair `LoadsPage`. `from_far` holds `GoesByVeneer`; an address has no far case, so `RefersFar (LoadAddress _)` is `⊥` |
| `Assembler.RefersToLabel (LoadAddress r)` | one `adr`, which reaches 1 MiB |
| `Follows.Follows` | two more fields, `loads_page` and `goes_far`, which say what the pair and the veneer do on the chip |
| `Lemmas.Appends` | `grows` has the list of jumps that it adds, and its `text` equation holds for a draft whose jumps have words (`JumpsReach`). `length-resolved`, `inside_resolved`, `length-text`, `text-append`, `resolved-append` take that fact too. `appends_jump`, `finished_meets` and `has_jump` have the AArch64's two forms of a conditional jump |
| `Lemmas.Detours.loaded_directly`, `has_plain_text` | `loaded_directly` has `base % 4 ≡ 0` as a hypothesis after the first, and its last is `All (Arrives …)`; `has_plain_text` has `has_branch ≡ false` |
| `Lemmas.Lengths.has_bytes`, `takes_room`, `is_brief` | they ask that the lowering has an instruction, and `InRange`. `is_brief` says 96 bytes, 24 words (`length-lower_spec`), where x86-64's is 15 bytes: the longest are those that work on memory in place, or multiply from it, at an `Indexed` address with a far offset |
| `Lemmas.Symbols` | `appends_reference` and `valid_with_reference`, by `Joins.appends_loaded` and `loaded_refers` |
| `Lemmas.Running` (`specs/Lemmas/Running.antt`) | `run_load_address`, `run_jump_out`, `run_branch_out`, `run_call`, `starts_low` and `ends_low` run the veneer and the pair as one step each (`run_veneer`, `run_page`) |

**Not mirrored**

- `Encoding`: every x86 byte function (`head`, `modrm`, `rex_prefix`, `opcode_bytes`, `direct`, `indirect`, `immediate`, `sized`, `constant`, `lea_wide`, `load`, `locked`, `float` …) and the numbers of a condition or an operation. They are what `codegen/baseline/lemmas/Thunks.antt` and the `Written` listings of `codegen/common` spell x86's bytes with, so those files need AArch64 copies.
- `Loaded`: `linked_stub`, `HasStub`, `routed`, `through`.
- `Assembler`: `LoadsFar` and `LoadsByStub` (the `lea` and `rorx` stubs), `field_for` (it is `fields_for`, a list).
- `Lemmas.Symbols`: `lands_far`, `jump_is`, `field_is_last`, `refers`. `Lemmas.Running`: `loads_target`, `run_load_far`, `run_jump_far`.
- `TheConstants` (x86's REX bytes).

**New**: `Lowering` (`lower_spec`, `real`, `condition`, `load_word`, `add_offset`, …), `Encoding.RattleRange`, `AllEncode`, `encode_all`, `Assembler.JumpWord`, `resolve`, `jump_bytes`, `JumpsInside`, `JumpsReach`, `LoadsPage`, `page_pair`, `GoesByVeneer`, `RefersNear`, `placeholder`, `prefix`, `jump_op`, `branch_word`, `Loaded.veneer`, `HasVeneer`, `ArePaged`, `aimed`, `aiming`, `Lemmas.Jumps`, `Lemmas.Joins.appends_loaded`, `Lemmas.Appends.whole-prefix`, `Lemmas.Symbols.whole-reference`, `reaches_page`, `Lowering.is_lowered`, and a clause of `lower_spec` for each constructor of `virtual/src/instruction.rt`.

## Flags that a form doesn't say

`Machine.antt` says which conditions may be tested after each instruction (`is_known`). A condition it doesn't say has no proof, so a generator has to write something else:

| Case | Instead |
|---|---|
| A signed condition after `Test`, `Inc` or `Dec`: only `Equal` and `NotEqual` are said | `Alu(Cmp, r, Imm 0)` after it, and test the flags of that |
| An unsigned condition after `Inc` or `Dec`, which keep x86-64's carry | `Alu(Add, r, Imm 1)` or `Alu(Sub, r, Imm 1)`, or a `Cmp` |
| `Test` has no memory operand | `Load` into a register, then `Test` |

## Facts that other units need

- The linker has to give, for a `Branch26` that has no veneer, a place and a target that are multiples of four and less than 128 MiB apart, and for a `Page21` that the target is within 2 ^ 20 pages. `Arrives` asks for it.
- The A64 chip (`Follows64`) proves `loads_page` and `goes_far`: the words of `page_pair` and of `veneer` are `adrp` and `add`, and `adrp`, `add` and `br x16`.
- A lowering with an atomic access has to contain exactly that access (`Rights`). The three `Locked` forms do.
- `lower_spec` follows `lower.rt`. When `lower.rt` changes, change `Lowering.antt` and `lowering_model.py` with it, and run `check.sh all`.
- `lower_spec` follows `lower.rt`'s `check`: `Mov32 d (Reg Rsp)` is accepted there and the model differs from the Rust (above).
