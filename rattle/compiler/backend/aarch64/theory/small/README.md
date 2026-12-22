# The small machine of AArch64

This is the AnTT library `A64Small`. It says what each instruction of `Instruction` (the type of `../../assembler/src/instruction.rt`) does on a machine that is much smaller than the model `A64` (`../../model/a64`). It is the analogue of `x86/assembler/specs/Machine.antt`, and the runtime and the tables are proved against it, as they are against that one, through `Chip64` and `Follows64` (unit D2), which say that the model does as this machine says. It isn't trusted. Nothing here is a hole or an axiom.

## Files

| File | What it has |
|---|---|
| `src/Flags64.antt` | `Flags64`, the sources of the condition flags; `test`, `is_known`; `flags_nzcv`, the four flags that each source stands for; `test_holds`, which says that the two agree |
| `src/Core64.antt` | `Core64`, the state; `set_register`, `read_zr`, `write_zr` and the rest; `effective`; words as the model has them (`wrap`, `load`, `stored`, `sign_extend`, ...) |
| `src/Machine64.antt` | `execute64`, `CanExecute64`, `MayGive64`, `access_of64`, `destination64`, and the functions that they use |
| `src/Tests.antt` | A few instructions on a state that is a variable: `cmp` and `b.lo`, `bl`, `ret`, a frame, an atomic |
| `tests/vectors/` | The machine against the processor: it runs on the vectors of unit B1 |
| `antt-project.json` | Mounts `Rattle.a64_assembler`, `Rattle.base` and `Rattle.object` from `build/mounts-proofs`, which `rattle-sync` makes from `bootstrap/mounts/modules-proofs`. A project that mounts this library or `A64` has to mount them from there too: two libraries of one name are refused |
| `check.sh` | `antt check src`, or `check.sh nf FILE NAME` to compute a value. Run `rattle-sync` first, and see `../../model/a64/README.md` for the cache |
| `coverage.sh` | The constructors of `Instruction` that `CanExecute64` doesn't allow |

## What is the same as x86's, and what is not

`execute64`, `CanExecute64`, `MayGive64`, `access_of64` and `destination64` have the shapes of `execute`, `CanExecute`, `MayGive`, `access_of` and `destination`. An instruction that ends at `next` is at `next - 4`, which is where a distance in a branch is from. A function of a word that the processor leaves a choice of (the bits of a NaN that an operation makes, and the three counts of bits) takes the word as `result`, and `MayGive64` says which it may be.

| | x86 | here |
|---|---|---|
| Registers | `register : Register → ℕ`, and `Rsp` is one | The same, with `Sp` for the stack pointer. Register 31 is the zero register in most places: `read_zr` reads 0, `write_zr` loses the write. `Mov`, an address's base and the source of `AluImm` use the stack pointer: `read_sp` and `write_sp`. `s.register Sp` is the stack pointer |
| Floats | `xmm`, low 64 bits, and `wide` | A vector register is 128 bits, as two halves: `vector` (low) and `upper`, and `vector128` is both. The scalar instructions read `vector` only, and each scalar write zeroes `upper`, as `CountBytes` and `AddBytes` do. The 16-byte instructions (`LoadVector`, `StoreVector`, `MoveVector` and `VectorBits`) move or combine all 128 bits |
| Flags | `unknown_flags`, `compared`, `compared_floats`, `carried`, `borrowed`, `exchanged` | `unknown_flags`, `compared`, `compared32`, `added`, `masked`, `compared_floats`. Each instruction on AArch64 that sets the flags sets all four, so all four are known after one. `flags_nzcv` gives them as the model's `Nzcv`. `test` is the direct comparison of two words after `compared`, and `holds` of the four flags after the others |
| Float text | `float_operation` and the like, from `RattleIeee` | The same, and what is the same text as the model's is the model's: `format_of`, `width_of` (as `float_bits`), `other_precision`, `direction`, `smaller` and `larger` (the minimum and the maximum), `signed_of` and `word_of_integer` of `A64.Insn.FloatLib`. So the chip's proofs (D2) need no lemma between two copies |
| Calls | `Call` pushes the return address | `bl` and `blr` write `x30`, `ret` goes to `x30`. Nothing is pushed |
| Thread pointer | none | `tpidr`, which `ReadThreadPointer` and `WriteThreadPointer` use |
| `Set` | keeps the upper bits | Writes all 64 bits, 0 or 1, as `cset` does |
| Division | `Div` and `Idiv` have to have a divisor that doesn't trap | A divisor of 0 gives 0, and the most negative number over -1 gives itself. Nothing traps |
| Rights | `Access` says reads, writes, updates | The same `Access` (`RattleFunction.Processor`). It says nothing of an access's order (acquire, release): that is for the threads proof (K1). `Barrier` has no access |
| Fallthrough | `CanExecute _ _ _ = Unit` | `CanExecute64 _ _ _ = ⊥`. An instruction is described here, or it can't run: a constructor that is added later is not run as a no-op |

## What `CanExecute64` asks

It is false for `Syscall`, `Undefined` and `Breakpoint`, which are the kernel's, and for what is not described. Otherwise:

- A carry (`adc`, `sbc` and their flag setters), `Set`, `Select` and `BranchIf` need the flags to be known.
- A load or a store through `Sp` needs `sp` to be a multiple of 16. That includes a pair, an atomic and an indexed access. The kernel sets `SCTLR_EL1.SA0`.
- An atomic, an acquire and a release access have to be naturally aligned. The processor of the vectors faults only if one crosses a 16-byte boundary (LSE2), and the model faults on any that is not aligned (`misaligned_access`), which is why it is asked here.
- A branch goes to a user address (`IsUserAddress` of `Rattle.a64_assembler.specs.Loaded`, which `Core64` re-exports: 48 bits of user space, where x86's are 47) that is a multiple of 4. The processor ignores the top byte of a target, and the machine doesn't.
- A load of a pair has two different registers, and a pair with a write back doesn't use its base register (unless that is `sp`). The architecture leaves those open.

## What a state relation has to carry (unit D2)

The machine leaves out some of the processor's state, and some of what it says holds only while that state is as follows.

- `FPCR` is 0: round to nearest, no flush to zero, no default NaN. `FPSR` is not in the machine, and no instruction here reads it.
- A register is below 2 ^ 64, a vector register below 2 ^ 64 in each half, and a byte below 256, as in x86's `are_words`.
- A float result that is a NaN may be any NaN (`HasFloat`), and one that isn't is exact. The upper half of a float register after a scalar write is zero. The processor's `FPCR` is required to be the default one by the registers of `A64Processor`.

## Checked against the processor

`tests/vectors/run.sh` records the vectors of unit B1 (`../../model/tests/vectors`) in the container and checks, for each vector that the processor ran to the end:

- what `execute64` makes of the state: the 31 registers and `sp`, the 24 float registers (both halves), `TPIDR_EL0`, the flags, and the 256 bytes of memory;
- where `destination64` goes, and the kind and the size of `access_of64`;
- that the claim `MayGive64 inst state result` holds for the processor's result, and that `CanExecute64` holds, which AnTT checks as proofs.

What it finds is in `tests/vectors/README.md`. The vectors are not in git, since the same seed makes the same ones.

## What is not done

- Nothing says that the model (`A64`) does what this machine does. That is `Follows64`, unit D2.
- Memory order. `Access` has none, and `Atomic` is one `updates` access, which on x86 is a full fence and here is not (K1).
- `FRound TiesAway` is described, and was checked on 37 cases of `frinta` that were recorded by hand, since B1's vectors have no case for it yet.
- The flag settings that no instruction of ours makes (the overflow alone, the zero with the overflow, and the ones that have both the negative and the zero flag) can't be a source here, so a state with those has `unknown_flags`.
