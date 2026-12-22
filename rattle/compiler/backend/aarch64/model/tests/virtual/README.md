# A hardware check of the lowering

The generator writes instructions of x86-64's shape, and `virtual/src/lower.rt` lowers each to AArch64's. The
proofs say that the lowered code does on the chip what `execute` of `aarch64/virtual/specs/Machine.antt`
says that the instruction does. This check runs that statement on the processor first, for a few thousand cases, so
that a wrong lowering or a difference of meaning shows before anyone proves it. Nothing here is proved, and nothing of
x86-64's model or of x86-64's execution is used: the reference is `Machine.antt`, by `antt nf`.

    ./run.sh                              what the defaults give (all groups, 3 cases for each unit of weight of a form, 2 minutes)
    ./run.sh --per-form 12 --chunk 25     the run of the results below (3,180 cases, about 6 minutes)
    ./run.sh --groups alu,float           some groups
    ./run.sh --forms 'Adc|Shift Shl'      the forms whose names match
    ./run.sh --resume                     report again from what the last run kept (state.pkl)
    ./selftest.sh                         shows that the check finds mistakes (see below)

It needs AArch64 Linux, `antt` on the path (or `ANTT`), python3, gcc and the GNU binutils. It puts its work in `WORK`
(by default a new directory) and its results in `OUT` (by default `results/` in it): `report.txt` (what is below),
`results.tsv` (a line for each case: the verdict, and what differs), `cases.tsv` (the cases with the words that they lowered
to). `results/` here has `report.txt` and `results.tsv` of the run below.

## Results (21 December 2026, the specs of the last commit of `aarch64/virtual`)

3,180 cases of 117 forms in 7 groups (`move` 816, `alu` 384, `arith` 408, `test` 300, `jump` 192, `locked` 288, `float` 792), each run on
the processor and on `Machine.antt`, and 17,806 probes of the flags.

- **No disagreement of the lowering with `Machine.antt`.** Every register, `Xmm0` to `Xmm7`, all 256 bytes of memory, the registers that must not
  change, the `pc` of each jump, and the stops of `Div`, `Idiv` and `Ud2` are as `Machine.antt` says in all 3,180 cases. All 972 `MayGive`
  lemmas, for the counts, the floats and the old values of the `Locked` forms that the processor gave, are proved by `antt check`. There are 9,407
  probes that are known and allowed, and every one agrees (`BUG` is 0).
- **What differs is the spec of the flags**, in three ways. `report.txt` has the counts for each flag setter and condition.
  1. *Gaps* (6,160 probes, and 46 `Cmov` and `JumpIf`): the assembler allows a condition after the instruction, and `Machine.antt` does not know it from the
     provenance. After `Add` and `Adc` only `Below` and `AboveOrEqual` are known, and they are the two that the assembler refuses. The assembler
     allows `Equal`, `NotEqual` and the four signed ones. After `Sub`: only `Below` and `AboveOrEqual`, where it allows ten (`Cmp` is complete: all ten). After
     `Sbb`: those two and `Less`, `GreaterOrEqual`, where it allows ten. After `And` and `Or`: `Equal` and `NotEqual`, where it allows the four signed ones too. After `Xor`: nothing
     (`compute`), where it allows the same six. After a `Locked CompareSwap`: `Equal` and `NotEqual`, where it allows ten. After `Locked Swap`, `Machine.antt` makes the flags unknown (`compute`), where the lowering (`swpal`) and the
     assembler keep them: a flag setter before a `Swap` loses its tests. Each of these is a test that the generated code may make and that the proofs have
     to be able to prove: the provenance has to say, after each of these instructions, what each condition tests.
  2. *The carry of an add* (364 probes in all, 254 after `Add` and `Adc`): `Machine.antt` says that `Below` after an `Add` is the carry (`carried`, x86-64's CF),
     and the lowering gives the opposite (`lo` is C clear, and `adds` leaves C set for a carry), so the case of `Cmov Below` and of `JumpIf` after an `Add`
     differs. The assembler refuses it, and the emit layer has `Carry` and `NoCarry` for it, which the virtual `Condition` does not have. `carried` is set
     by `Add` (a carry) and by `Sub` (a borrow) with the opposite polarity on the chip, and `Below` is right for the second and wrong for the first. Three cases of the
     first run of this check (`Cmov Below`, `JumpIf Below` and `JumpIf AboveOrEqual` after an `Add`) are what that looks like in registers and in the `pc`.
  3. *The floats* (110 probes): after `Ucomis`, `Machine.antt` knows every condition (`compared_floats`), as x86-64's flags with a NaN counted as both equal and below. The processor agrees
     for `Parity` and `NoParity` (192 of 192) and differs on the other ten for some of the cases that have a NaN (the assembler refuses these ten, and has the
     `Float` conditions for them, which the virtual `Condition` does not have either).
  So the lowering is what the assembler's table (`virtual/src/assembler.rt`) says. The proof statement `Follows` for these three needs the virtual machine to change, not the lowering.

## What a case is

A case is a state of the virtual machine (`Core`: the 16 registers, `xmm0` to `xmm7`, 256 bytes of memory) and a few
steps, which are instructions in the notation of `virtual/specs/Instructions.antt`:

1. maybe an instruction that sets the flags, so that the flags have a provenance (`Alu Cmp`, `Alu Add`, `Alu And`, or for
   `Adc` and `Sbb` the chain that the assembler wants);
2. the instruction under test;
3. `Set c r` for each of up to eight conditions `c`, into registers that nothing wrote: the probes.

`virt.py` does this for each case:

1. `lower_spec` of `virtual/specs/Lowering.antt` gives the AArch64 words of each step, by `antt nf`. (`virtual/tests/lowering/check.py`
   is what compares `lower_spec` with the Python copy of `lower.rt`.)
2. `record` (`../vectors/record.c`, which takes a sequence of words) runs them on the processor. The state starts as
   the virtual registers in the registers that `real` says (`Rax` is `x9`, `Rsp` is `sp`, ...), `Xmm0` to `Xmm7` in the low halves of
   `v0` to `v7`, the window at `0x300000001000`, random flags, and random values in every other register (`x8`, `x10` to
   `x15`, `x18`, `x22` to `x26`, `x30`, `v8` to `v15`, `v20` to `v31`), and in `x16`, `x17` and `v16` to `v19`.
3. `execute` of `Machine.antt` runs the same steps on the same virtual state, by `antt nf`. Each step is given the address
   after it as the processor has it (`next`), so that `Relative` and `LoadAddress` mean the same.
4. The two are compared.

What is compared:

- the 16 registers (`Rsp` with `sp`), `Xmm0` to `Xmm7` (the low 64 bits), the 256 bytes of memory;
- that nothing else changed but `x16`, `x17` and `v16` to `v19`, and that nothing outside the window was written;
- for a jump, the `pc` after it, against `destination`;
- for a case with `Div` or `Idiv` of 0 (or of the most negative number by -1) that the processor stops with `SIGTRAP`, since
  `CanExecute` rules those out and the lowering stops them on purpose; `Ud2` has to give `SIGILL`;
- the result that `Machine.antt` leaves free (`MayGive`: a count of `Bits`, a float, the old value of a `Locked`) is the processor's, and
  `antt check` proves that `MayGive` allows it. A number that it does not allow is a difference.

**The flags** are compared through the probes. `Machine.antt` keeps a provenance of the flags (`compared`, `carried`, `borrowed`,
`exchanged`, `compared_floats`), and says which conditions `is_known` from it and what `test` gives. The processor gives what the lowered
`Set c r` made of its flags. The assembler (`virtual/src/assembler.rt`, `accepts`) allows some conditions after each kind of flag setter.
Each probe is one of these:

| Verdict | The condition is known to `Machine.antt` | The assembler allows it | The two agree | Means |
|---|---|---|---|---|
| `agree` | yes | yes | yes | what the proof needs, and it holds |
| `BUG` | yes | yes | **no** | a wrong lowering, or a wrong `Machine.antt` |
| `gap` | no | yes | | the generator may write it, and the spec cannot say what it does: the provenance has to be richer |
| `generous=` | yes | no | yes | the spec says more than the assembler lets be used, and it is true |
| `generous!=` | yes | no | no | the spec says what is false of the lowering (the assembler refuses it, so no generated code is wrong, but a proof of `Follows` for `is_known` would fail) |
| `ignored` | no | no | | |

`Carry`, `NoCarry` and the `Float` conditions of the emit layer (`types.rs`) are not conditions of the virtual machine yet, so they are not probed.

## The forms

| Group | Forms |
|---|---|
| `move` | `Mov` (register, memory, number), `MovAbs`, `Lea`, `LeaWide`, `Load`, `Store` at 8, 16, 32 and 64 bits, `ZeroExtend`, `SignExtend`; `Rsp` as a base, a source and a destination, offsets from 0 to 2^31, and the numbers that need one, two, three or four `mov`s |
| `alu` | `Alu` of the eight operations on a register, memory, and a number (all the sizes of number that `add_offset` and `immediate` tell apart), on any register but `Rsp` and `Rsp` too; `Adc` and `Sbb` after the flags they need |
| `arith` | `Imul`, `Cqo`, `Mul`, `Div`, `Idiv` (and their stops), `Shift` and `ShiftImm` of `Shl`, `Shr` and `Sar`, `Rorx` |
| `test` | `Set` and `Cmov` of each condition after each kind of flag setter, `Bits` of `Popcnt`, `Lzcnt` and `Tzcnt` |
| `locked` | `Swap`, `Add` and `CompareSwap` at four widths, with the flags after the last |
| `float` | `ToXmm`, `FromXmm`, `Float` (add, sub, mul, div, sqrt, the four roundings), `MulAdd`, `Ucomis`, `IntToFloat`, `FloatToInt`, `FloatToFloat`, in both precisions, over zeros, infinities, NaNs, subnormals and the numbers where the conversions saturate |
| `jump` | `Relative` of `Jump`, `JumpIf` and `LoadAddress`, `JumpIndirect`, `Pause`, `Ud2`, `Syscall` |

Every instruction that does not set flags (all of `move`, most of `test`, `float`) comes after a flag setter and before probes, so that the
case also checks that the lowering leaves the flags as they were.

## Not here yet

- Calls and frames: `Call`, `CallIndirect`, `Ret`, `EnterFrame`, `LeaveFrame`, and
  the instructions that x86-64 does not have (`Fence`, `LoadAcquire`, `Trap`, the 32-bit and indexed forms of the quick generator, `Xmm8` to `Xmm15`).
  A form for each is easy to add to `forms.py` when the virtual types have them.
- The check does not look at the quick generator's forms (`Mov32`, `Alu32`, the indexed forms, and the others), because the virtual `Instruction` has none.
