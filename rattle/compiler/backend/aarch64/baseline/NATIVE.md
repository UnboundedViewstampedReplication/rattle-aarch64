# Native emission

The generator writes x86-64's instructions, and `virtual/src` lowers each to AArch64's. Where it writes an AArch64 instruction itself, beside those, that is a native emission. This file lists every one, so that a reader of the proof knows which x86 sequence each stands for.

A native emission is a call of `Codegen::emit_native`, `Assembler::emit_native`, `jump_native`, `refer_native` or `near_jump_native`, or a use of `native_address`, `native_word` or `native_sum`. It also covers a whole assembler of native instructions, such as the routines of `memory/routines.rt`. Add a line when you add a call, and change it when you change the call. A call that is in none of these lines is a bug.

One line each: the file, the function, the x86 sequence it replaces, and what the native one does differently, if anything.

| File | Function | x86 sequence it replaces | What differs |
|---|---|---|---|
| `src/memory/routines.rt` | `copy_routine` | `few_bytes` (a piece at each end, up to 16), then `Mov Rax Rdi; Sub Rax Rsi; Cmp Rax Rdx; JumpIf Below` to pick downward, then `all_bytes`: 32-byte `LoadWide`/`StoreWide` turns, 8, 4 and 1 byte turns | A native `a64_assembler::Assembler` writes it. A 32-byte piece is two `ldp` and two `stp` through `x9`, `x3`, `x16`, `x17`, since there is no vector register. A comparison with a number is `subs xzr` with an immediate, or through `x16`. A conditional jump is the assembler's: the opposite branch over a `b`. Alignment is tested with `ands xzr` and a mask in `x16`. It changes only `x9`, `x3`, `x2`, `x1`, `x0`, `x16`, `x17`. |
| `src/memory/routines.rt` | `fill_routine` | `MovAbs Rax 0x0101010101010101; Imul Rax Rsi`, then `all_bytes` with `SpreadWide` to fill 32 bytes | `mul x9, x16, x1` with `x16` the pattern. The wide stores write `x9`, `x3`, `x16`, `x17`, all set to the pattern once, where x86-64 broadcasts into `ymm15`. The byte in `x1` has no other bit set, as before. |
| `src/memory/routines.rt` | `compare_routine` | `Cmp Rdx 32` and `many`: `EqualWide` and `SignsWide` over 128 bytes a turn, then 32-byte, 8, 4, 2 and 1 byte `Cmp`s, then `Sub`, `Tzcnt`, `Shr`, `Shl`, `Shr`, `Cmp`, `Set`, `Cmov` to order the differing bytes | Four words are combined as `eor`, `orr` into `x9` and tested with `cbnz`, in place of the wide equality and the sign mask. The lowest differing byte is found with `rbit` and `clz` for `tzcnt`. The order is `cset ne` and `csel lo` with -1 from `movn`. |
