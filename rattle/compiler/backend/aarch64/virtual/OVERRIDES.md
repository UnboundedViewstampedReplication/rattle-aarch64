# What differs from `x86/assembler`'s text

The files of this crate, as the crate named `assembler` that the overlay gives the proof crates. Each is a whole-file copy of the x86-64 one of the same name, with the named definitions changed, or new. A file that is not named here is x86-64's text. `README.md` has what each changed name means.

- `specs/Allows.antt`, `specs/Ieee.antt`, `specs/Labels.antt`, `specs/Running.antt`, `lemmas/Bytes.antt`, `lemmas/Encoding.antt`: x86-64's text, as it is. (`specs/Machine.antt`, `specs/Follows.antt` and `specs/Running.antt` take the V-link rules of PROOF-PLAN B.2 in unit F2: `link` in `Core`, `Call`, `CallIndirect`, `Ret`, `EnterFrame`, `LeaveFrame`, `Trap`, `LoadAcquire`.)
- `specs/Instructions.antt`: the names of `src/instruction.rt`'s `Instruction`, written by `gen/generate_types.py` and the same text as `baseline/refinement/specs/Instructions.antt`.
- `specs/Lowering.antt` (new): `lower_spec`, what `virtual/src/lower.rt` writes for each instruction, and `is_lowered`, its `check`.
- `specs/Encoding.antt`: `encode` is the bytes of `lower_spec`; `InRange` and `RattleRange` are new. x86-64's byte functions are not here.
- `specs/Loaded.antt`: passes on the native `Rattle.a64_assembler.specs.Loaded`, so that `IsUserAddress` is `a < 2 ^ 48` and not `a < 2 ^ 47` (the 48-bit user space of PROOF-PLAN B.4), and `IsLoaded` has `is_aligned`. `rotate_right` stays here.
- `specs/Assembler.antt`: jumps are a word that `finish` writes (`JumpWord`, `resolve`), a branch that doesn't reach goes to a veneer, an address is `adrp` and `add` (`LoadsPage`), and `IsValid` has `whole`. There is no `LoadsFar` or `LoadsByStub`.
- `specs/Follows.antt`: `loads_page` and `goes_far` in `Follows`.
- `specs/Lemmas.antt`, `specs/Lib.antt`: the module lists of this crate (`Jumps` is new, `Stubs` and `TheConstants` are not there).
- `specs/Lemmas/Running.antt`: `run_veneer`, `run_page`, and the lemmas that run them in place of x86-64's far forms.
- `lemmas/Appends.antt`: `grows` has the jumps it adds; the jump lemmas have AArch64's two words for a conditional jump; `valid_with_bytes` takes `length more % 4 ≡ 0`; `2 ^ 48`.
- `lemmas/Detours.antt`: `loaded_directly` has `base % 4 ≡ 0`, and its last hypothesis is `Arrives`.
- `lemmas/Joins.antt`: `appends_loaded` has `is_aligned` and takes `length more.bytes % 4 ≡ 0`.
- `lemmas/Labels.antt`: the type of a jump.
- `lemmas/Lengths.antt`: `length-encode`, `length-lower_spec` (15 words), `is_brief` (60 bytes), and a bound for each helper of `lower_spec`.
- `lemmas/Symbols.antt`: `appends_reference` and `valid_with_reference` for a branch, a pair and a veneer; `2 ^ 48`.
- `lemmas/Jumps.antt` (new): the words of a jump, `resolve` and its length.
- `lemmas/Stubs.antt`: not here. Its x86-64 text is about the stubs of `lea` and `rorx`, and the A64 statement is about veneers (unit I2's `Rattle.object.specs.Veneers`), which is not written.
- `tests/src/tests.rt`: the twin of `x86/assembler/tests`, with AArch64's bytes and relocations. `moves_wide_pieces` is x86-64's only: there are no 32-byte instructions. `tests/src/lib.rt` is a link.
