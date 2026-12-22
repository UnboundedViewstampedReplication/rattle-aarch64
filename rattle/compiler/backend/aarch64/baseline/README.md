# The baseline generator for AArch64

The twin of [`codegen/baseline`](../../codegen/baseline). It has the crate name `x64_backend` and the same public items, so the crates above it compile unchanged, and it compiles a function in one pass with every value in the frame, as the original does. Nothing here is proved yet: the specs and proofs are not here, and the contracts are back only where the code is the same as the original's. `unproved()` refuses under `proved_only`, as x86-64's does.

## The emit layer

The generator keeps writing x86-64's instructions, with the registers that have those roles (`Rax` is `x9`, `Rdi` is `x0`, and so on, as in [PORT.md](../PORT.md)). `src/emit/` lowers each one to AArch64's as it is written:

| File | What it has |
|---|---|
| `types.rt` | `Instruction`, `Register`, `Source`, `Condition` and the rest, with x86-64's names and shapes |
| `assembler.rt` | `Assembler`, with x86-64's methods, and the checks below |
| `lower.rt` | The lowering of each instruction |

A memory operand, a number that one add or subtract can't hold, and an offset that a load or store can't hold all go through `x16` and `x17`, which are the layer's scratch. A function has a frame record (`EnterFrame`, `LeaveFrame`), `sp` is always a multiple of 16, and a call is `bl`. The top of `src/emit.rt` has the register map, the frame rules, and a table of what each instruction leaves in the flags.

Code that wants AArch64's own instructions writes them beside these, to the same code: `emit_native`, `jump_native`, `refer_native` and `near_jump_native`, with `native_address`, `native_word` and `native_sum` for what a native instruction can't hold. Labels are shared. Nothing is known of the flags or `rdx` after a native instruction.

## What it refuses

The assembler tracks, from the last label on, which instruction set the flags and whether `rdx` is known. When an instruction or a test would not do what it does on x86-64, it panics with a message instead of writing code. In brief:

- A carry after `Add` is `Carry`, not `Below`. After `And`, `Or` and `Xor` only `Equal`, `NotEqual` and the signed tests are allowed. After a shift, a multiply, a divide, a bit count or a call, no test is.
- `Adc` only follows an add, and `Sbb` only a subtract or compare.
- After `Ucomis` a NaN is `Parity`, and the tests are `FloatEqual`, `FloatNotEqual` and the four ordered `Float` ones. `Equal` and `NotEqual` are refused there, since x86-64's `Equal` holds for a NaN.
- `Div` needs `rdx` set to 0 right before it, and `Idiv` a `Cqo` right before it.
- `Rsp` is a register of `Mov`, `Lea`, `Load`, `Store`, `Alu` and `Cmov` only (and a base): AArch64 reads register 31 as zero in a shift, an extend, a multiply or a bit count, so `check` refuses it there. It is not the base of `Locked`, `LoadAcquire` or `StoreRelease` either, since an atomic access on `sp` faults if `sp` is not aligned to its size, and nothing says it is.

The table in `src/emit.rt` is the full list. A label makes everything unknown, and then any test is allowed, so the checks catch what is next to its flags and no more.

A refusal is not an error when the crate builds. `try_emit`, `try_jump` and `try_refer` return `Err(Unfaithful)` when the generator runs a path that has one, and `emit`, `jump` and `refer` panic on it. A bug that remains shows up when the generator compiles a function that takes that path, which is first of all stage 2, over all the compiler's crates. `lower_instruction` and `check` give the same `Err` for the instructions that no earlier instruction can make right, such as a 32-bit shift by 32.

## What differs from x86-64 and can't be refused

`DELTAS.md` lists every instruction whose lowering differs in meaning, and `NATIVE.md` every place where the generator writes an AArch64 instruction itself.

- A NaN that a float operation makes has AArch64's bits, not x86-64's.
- A division by zero, and `Idiv` of the most negative number by -1, stop with `brk` (`SIGTRAP`), where x86-64 faults with `SIGFPE`.
- A locked instruction orders only its own address. `Fence` (`dmb ish`) is the barrier, and `LoadAcquire` (`ldar`) the acquiring load. A MIR fence is emitted as a `Fence` and then x86-64's locked add of 0 to the frame's own byte: the barrier orders the thread's other accesses, so nothing rests on whether `ldaddalb` is a full barrier, and the add is the atomic update by which the proof's model performs a fence. It costs one atomic more than `dmb ish`.
- A narrow `Locked` gives its old value zero-extended, where x86-64 writes only the low part.

## What was tested

The generator can't run yet, since the compiler that runs here still emits x86-64, so the lowering is tested apart from the crate, in `tests/lowering/`. `./run.sh` there runs it on an AArch64 core (in the `rattle` Docker container, if this isn't one). `lowering_model.py` is a copy of `lower.rt`, written line by line in Python, that writes GNU assembler text. For each case in `cases.py`, `harness.py` builds that text into a C program that sets the registers and memory, runs it, and compares every register and the memory it wrote with an x86-64 reference written in Python. That is about 58,000 vectors, with edge values and random ones, and they cover:

- constants, and every ALU operation with register, memory and immediate operands (small, negative, shifted and large), with the flags that follow;
- `Add`/`Adc` and `Sub`/`Sbb` chains, and `lea` with offsets up to 2 GiB;
- loads and stores of each width at small, large, negative and unaligned offsets, and `LoadAcquire`;
- multiply, divide, shifts, rotates, bit counts, `Cmov`, `Set` and extends;
- the three locked operations;
- `sp` arithmetic;
- float comparisons with NaNs and infinities, and `FloatToInt`.
- what the quick generator adds: 32-bit forms and their flags, operands with an index and a scale, `Extend`, bit fields, release stores, floats in memory, and 32-bit conversions.

Keep `lowering_model.py` in step with `lower.rt`: the test shows that the model is right, and `lower.rt` is right only as far as the two agree. What isn't covered:

- The Rust of `lower.rt` and `assembler.rt` itself, since the model is a copy of it. It compiles and nothing more is shown.
- The checks in `assembler.rt`.
- `EnterFrame` and `LeaveFrame`, the traps on division, and the float operations other than comparison and `FloatToInt`.
- Every file that uses the layer: only `rattle-check` has run on them. The generator has not yet compiled a function.
