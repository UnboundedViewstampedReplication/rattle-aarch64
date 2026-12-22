# A model of the AArch64 instructions that the compiler emits

This is the AnTT library `A64`. It says what each instruction of `Instruction` (the type of `../../assembler/src/instruction.rt`) does to a thread's registers and memory, and which word it is. Nothing here is proved yet beyond `antt check`. A hardware recording is what tests it (unit B1, B2), and the round trip of the encoder is unit B3.

It is not a model of the whole architecture: no exception levels, no paging, no system registers but `TPIDR_EL0`, `FPCR` and `FPSR`, no exclusive monitor. A word that is not an instruction of the type has no meaning here.

## Files

| File | What it has |
|---|---|
| `src/Base.antt` | Words: `wrap`, `field`, `sign_extend`, `rotate_right`, memory as `load` and `stored`, `word_of` |
| `src/State.antt` | `State`, `Nzcv`, `Access`, `Order`, `Trap`, `Fault`, `Outcome`; register and memory helpers |
| `src/Registers.antt` | `Register` and `Fp` as numbers and back, `read_zr`, `read_sp`, `write_zr`, `write_sp`, `effective` |
| `src/Conditions.antt` | `holds`: whether a condition holds of the flags |
| `src/Insn/{Int,Mem,Atomic,Branch,Float,Vector}.antt` | One group each: `exec`, `access_of`, `decode` |
| `src/Insn/IntOps.antt`, `src/Insn/FloatLib.antt` | Helpers of the integer group (arithmetic on numbers, flags, bit counts, `condition_of`, `or_else`) and of the float group (IEEE results, NaN and `FPSR` rules, on `RattleIeee`) |
| `src/Proofs/RoundTrip.antt` and `src/Proofs/RoundTrip/` | The round trip of the encoder: `decode (word_of (encode i))` is a canonical form of `i`, and `run_word (word_of (encode i)) s = exec i s` (unit B3, in progress) |
| `src/Step.antt` | `exec`, `access_of`, `decode` and `run_word`, which ask each group in turn |
| `src/Harness.antt` | `state_of` and `summary`: states and outcomes as lists of numbers |
| `src/Tests/{Smoke,Int,Mem,Atomic,Branch,Float,Vector}.antt` | `Smoke` runs one word end to end. The others are each group's hand cases, by `refl`, worked out from the manual |
| `check.sh` | `antt check src`, or `check.sh nf FILE NAME` to compute a value |
| `coverage.sh` | The instructions that no group describes yet |

## The state

`State` has `x` (x0 to x30), `sp`, `pc`, `nzcv`, `vec` (v0 to v31, 128 bits), `tpidr`, `fpcr`, `fpsr` and `bytes`. Registers hold numbers below 2 ^ 64. Each instruction keeps that, and writes through `set_gpr_zr` or `set_gpr_sp`, which wrap. `pc` is the address of the instruction that is to run.

`exec i s` is an `Outcome`. `stepped s'` has `pc` at the next instruction. `trapped t s'` is a system call (state at the next instruction), a breakpoint or an undefined instruction (state at the instruction). `faulted f` is where the model says nothing: a stack access with `sp` not a multiple of 16, an atomic, acquire or release access that is not naturally aligned, or an instruction that no group describes. A proof has to show that these don't happen.

`access_of i s` is what the instruction does to memory, if anything: one access at an address of a size, with an `Order`, or a `fence`. A pair is one access of 16 bytes. The layer above decides whether the access is allowed. `exec` reads memory from `s.bytes` and writes there, and checks no rights.

## Register 31

The number 31 means the stack pointer in some places and the zero register in others, as the architecture says. `Instructions.antt` and `instruction.rt` say which for each instruction: `Mov` and the address of a load or store use the stack pointer, `AluImm` does for the source and, unless it sets flags, for the destination, and the other register forms use zero. Read with `read_zr` or `read_sp`, and write with `write_zr` or `write_sp`. A write to the zero register is lost.

## Writing a group

1. Fill `exec`, `access_of` and `decode` of your file. They answer `none` for an instruction that is not yours, so `Step` goes on to the next group. An instruction that two groups answer is a mistake: `coverage.sh` shows what nobody has.
2. `decode` is the inverse of `encode` (`Rattle.a64_assembler.specs.Encoding`) for the words that it writes. It takes the bits with `field word low width` and the register with `register_of`. It need not decode a word that `encode` never writes, and it must not decode a word that is another group's. The round trip says `exec (decode (encode i)) = exec i` (unit B3).
3. Where the architecture leaves a result unspecified, don't pick one. Answer `faulted unmodelled`, and tell proof-map.
4. Put helpers and lemmas in your own file under `src/Insn/` (for example `src/Insn/IntLemmas.antt`) and add it to `src/Insn.antt`. Don't change `Base`, `State`, `Registers`, `Conditions`, `Step` or `Harness`. Ask proof-map, which owns them.
5. Check with `check.sh` in the container, in the tree that `rattle-sync` copies, for example:

        rattle-sync
        docker exec rattle bash -c 'cd /home/dev/tree/rattle/compiler/backend/aarch64/model/a64 && AGENT=<you> ./check.sh'

   The result is the line `1 library checked together: … N declaration(s) admitted, 0 not`. No hole, no axiom.

## Summary of an outcome

`Harness.summary addresses outcome` is a list of numbers. A recording of a real run has the same list, so a test is an equality of lists.

| Position | Value |
|---|---|
| 0 | How it ended: 0 ran, 1 system call, 2 breakpoint, 3 undefined instruction, 4 and 5 faults (a stack or an alignment fault, which the hardware shows as one bus error), 6 unmodelled |
| after a fault | Nothing |
| 1 | `pc` |
| 2 to 32 | x0 to x30 |
| 33 | `sp` |
| 34 | the flags as one number: negative 8, zero 4, carry 2, overflow 1 |
| 35 to 66 | v0 to v31, each a number below 2 ^ 128 |
| 67, 68, 69 | `TPIDR_EL0`, `FPCR`, `FPSR` |
| 70 on | the bytes at the addresses that were asked for, in order |

`state_of xs sp pc nzcv vs tpidr fpcr fpsr memory` builds the state: `xs` are x0 to x30 and `vs` v0 to v31 (zero where the list stops), and `memory` is address and value pairs in one flat list (an address not listed holds 0). Compute a value with `./check.sh nf src/Tests/Smoke.antt start`.
