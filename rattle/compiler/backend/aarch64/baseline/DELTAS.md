# Where the lowering differs from x86-64

The instructions of `virtual/src/instruction.rt` whose lowering doesn't mean what x86-64's instruction means, in every case. For each, the assembler either refuses the use that would differ (`virtual/src/assembler.rt`, `Unfaithful`) or the difference is one of the three that don't count: a narrow `Locked` zero-extends its old value, a float operation's NaN has AArch64's bits, and a division fault is `SIGTRAP`, not `SIGFPE`. Nothing else is left out. `Set` and `FloatToInt` are faithful now, and have no line here.

One line each: the instruction, what x86-64 does, what the lowering does, and what follows.

- `Alu(Add|Adc)`, `Alu32(Add|Adc)`: carry is `Carry` and `NoCarry`. `Below`, `AboveOrEqual`, `BelowOrEqual` and `Above` mean x86-64's carry flag there, and the lowering has the opposite one of a subtract, so they are refused. The signed tests and `Equal` hold.
- `Alu(Cmp|Sub|Sbb)`, `Alu32(...)`: the flags are x86-64's, so every integer test holds. `Parity`, `Carry` and the `Float` ones are refused.
- `Alu(And|Or|Xor)`: the zero and sign flags are x86-64's, and the carry and overflow ones are cleared on both machines, but the carry has the other sense for unsigned tests. Only `Equal`, `NotEqual` and the signed tests are allowed after.
- `Alu(Adc)` after `Cmp`, `Sub`, `Sbb` or `Ucomis`, and `Alu(Sbb)` after `Add`, `Adc`, `And`, `Or`, `Xor` or `Ucomis`: the carry in is the opposite one, so they are refused. A chain of `Add` and `Adc`, or of `Sub` and `Sbb`, holds.
- `Alu` on `Rsp`: sets no flag, but `Cmp`'s. Any test after another is refused.
- `Shift`, `ShiftImm`, `Imul`, `Mul`, `Bits`, `Locked(Add)`, `FloatToInt`, `Shift32`, `ShiftImm32`, `Imul32`, `Bits32`, `FloatToInt32`, and a call: x86-64 sets flags, and the lowering sets none, or other ones. No test is allowed after them.
- `Div`, `Idiv`: x86-64 divides `rdx:rax`. The lowering divides `rax` alone, so `Div` needs `rdx` set to 0 right before and `Idiv` needs `Cqo` right before, with no write to `rax` between. Otherwise they are refused.
- `Ucomis`: a NaN is `Parity`. `Equal` and `NotEqual` are refused after it, since x86-64's `Equal` holds for a NaN. `FloatEqual` is equal and not a NaN, `FloatNotEqual` is unequal or a NaN, and `FloatLess`, `FloatLessOrEqual`, `FloatGreater` and `FloatGreaterOrEqual` are false for a NaN, and for no x86-64 test. `Less` and `LessOrEqual` after it are true for a NaN, and are refused.
- `Locked`: x86-64's `lock` instruction is a full barrier. The lowering's is an atomic that orders only its own address, so ordering of other accesses comes from `Fence`. A MIR fence is a `Fence` and then x86-64's locked add: two instructions, since the model performs a fence only by an atomic update, and one atomic more than `dmb ish`.
- `Rsp` as a register of any instruction but `Mov`, `Lea`, `Load`, `Store`, `Alu` and `Cmov`, and as the base of `Locked`, `LoadAcquire` or `StoreRelease`: AArch64 reads register 31 as zero in those, or faults on an atomic access at an unaligned `sp`, so `check` refuses them (`check` and `named` in `virtual/src/lower.rt`).
- `Load`, `Store`, `Mov` from memory: x86-64 orders them as TSO does. AArch64 doesn't, so an atomic access in the generator is a `LoadAcquire`, a `StoreRelease` or a `Fence`, and no plain access means more than a relaxed one.
- `CallIndirect`, `Call`, `Ret`: the return address is in `x30`, not on the stack. A function with a call has a frame (`EnterFrame` and `LeaveFrame`), and `sp` is a multiple of 16. `Lea` or `Alu` on `Rsp` to a number that isn't one is wrong, and nothing refuses it.
- `EnterFrame`, `LeaveFrame`, `Fence`, `LoadAcquire`, `StoreRelease`, `Trap` and the bit-field, indexed and 32-bit forms have no x86-64 instruction of the same name: each is defined in `virtual/src/instruction.rt` by what it does.
- `Mov` of a register to itself, and `Lea` or `LeaWide` of a register plus 0: x86-64 writes the instruction. The lowering writes one `nop`, so that no lowering is empty.
- `Relative(LoadAddress(Rsp))`: the lowering refuses it, as x86-64's stubs do.
