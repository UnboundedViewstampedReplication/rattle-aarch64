# Hardware vectors

This is the oracle of the AArch64 model. For each instruction that the compiler emits, it runs
the instruction on a real AArch64 processor, on edge values and on random ones, and writes down the state
before and after. `check.sh` turns each of these *vectors* into an AnTT lemma that the model has to prove.
Nothing here is proved. It needs no model, and no model is read from Arm's or Sail's files.

On AArch64 Linux:

    ./run.sh                         about 10 seconds
    ./run.sh --count 200             a short run (the control class always has its 672 table cases)
    ./run.sh --only integer,float    some classes
    ./run.sh --encoding              also checks, with antt, that every `inst` encodes as its `word` (4 minutes)
    ./check.sh                       records, and checks the model against the vectors

The vectors go in `OUT`, by default a new directory, which the run prints. They are not in git, because the same seed
makes the same ones. What is in git is the recorder, the generator, the checks and `sample/`, the first vector of each
form and file (391 vectors). `sample/` changes only if a different processor gives different answers. A run that is not
the whole set (`--only`, `--count`, `--seed`) leaves it alone.

For each class there are two files. `CLASS.tsv` has the vectors that ran on (`end` is `ok`) and the system
calls (`SVC`). `CLASS-faults.tsv` has those that stopped at a signal, whatever the signal (a fault of a data access,
a fetch at a bad branch target, `udf`, `brk`), so the checker can have one rule for each file.

## The files

| File | What it is |
|---|---|
| `record.c` | Runs one case at a time on the processor, and writes the answer. |
| `classes.py` | Makes the cases: six classes, a fixed seed, `as` for the words. |
| `verify.py` | Writes the vector files from the recording (`finish`), and checks the run: every case has its vector and did what it was meant to, every constructor of `Instruction` has vectors, 86 cases worked out by hand, and the architecture's tables. Also writes the counts and the sample. |
| `encoding.sh` | Checks with `antt` that `encode inst = word` for every vector (the check of `assembler/tests/encoding/check.sh`, on these instructions). |
| `run.sh` | Does all of it. |
| `encodes.py`, `BUILD.bazel` | The Bazel test `encoding_sample_test`, which needs no hardware: every constructor of `Instruction` has a form, each `inst` of `sample/` encodes as its `word`, and this file says how many vectors `sample/` has. |
| `check.sh`, `b2.py`, `gen_lemmas.py` | Check the model against the vectors. |

## What a vector is

One line, eleven fields separated by tabs. Lines that begin with `#` are comments.

    id  class  inst  asm  word  in  memin  out  memout  end  note

| Field | Meaning |
|---|---|
| `id` | `class-00000` and up. |
| `inst` | The instruction as `assembler/specs/Instructions.antt` writes it, in the notation of `assembler/tests/encoding/cases.tsv`: `Alu AddFlags X2 X0 X1`, `Relative (BranchIf Equal) 8`, `Load Bits64 X7 (record { base = X8; offset = pos 32 })`. |
| `asm` | The same in GNU assembly. |
| `word` | What the GNU assembler makes of `asm`, as eight hex digits. This is what ran. |
| `in` | The state to start from, as `name=hex` words separated by spaces. |
| `memin` | `-`, or `address:bytes`: 256 bytes at `0x300000001000`, in memory order, as hex. |
| `out` | The state afterwards, in the same notation. |
| `memout` | The same 256 bytes afterwards, or `-`. |
| `end` | `ok`, `SVC`, or what stopped the instruction (see below). |
| `note` | `-`, or words separated by commas. `misaligned-ok`: an atomic, `ldar` or `stlr` whose address is not a multiple of its size, which ran all the same (the processor takes it inside one 16-byte granule), where the model deliberately faults (62 in `atomic.tsv`, 10 in `memory.tsv`). `tagged`: the address of a branch or an access has a top byte that is not 0, which the hardware ignores and the model keeps in the number (24 in `control.tsv`, and 37 that fault, in the `-faults` files). |

**Registers.** `x0` to `x30` (16 digits), `sp`, `v0` to `v31` (32 digits: the whole 128-bit register, high
half first), `nzcv` (one digit: N is 8, Z is 4, C is 2, V is 1), `fpsr` (8 digits), `tpidr` (the
register `tpidr_el0`) and `pc` (16 digits, absolute).

**The start.** `in` names the registers that the instruction reads or writes (a destination starts with a
random value, so that a write shows). Every register that it leaves out is 0, except `sp`, which is
`0x300000001080`. FPCR is always 0, which is round to nearest, no flush to zero, no default NaN. `pc` is always
`0x200000000800`, the address of the instruction. `nzcv` is always named, and is random for most cases.

**The end.** `out` names every register that `in` names or that the instruction changed, and always
`nzcv` and `pc`. So a lemma says: the model's state after the instruction is the state before it, with the
registers of `out` set, and nothing else is different. `pc` is the address of the next instruction
(`0x200000000804` if the instruction fell through, or the target of a branch).

**The memory.** The data area is the three pages `0x300000000000` to `0x300000003000`, all zero but for the 256
bytes of `memin`, which are random. A case keeps its accesses inside those 256 bytes, but for the ones that
are meant to fault. Nothing else is mapped, but the code page. If any byte outside `memin` changed, `memout`
ends with ` stray`. That has never happened.

**`end`.** `ok` means that the next instruction was reached: that is, a `brk` word of the code page. The code
page is `0x200000000000` to `0x200000001000`, all `brk #0xf00` but for the instruction at `0x200000000800`, so a
branch of up to 2 KiB either way lands on one (a branch to `0x200000000800` is never made, as it would not stop).
Anything else is `SIGNAME:si_code:si_addr`, and `out` is the state at the signal:

| `end` | Meaning |
|---|---|
| `SIGSEGV:1:A` or `:2:A` | An access, or a fetch of the target of a branch, at an address `A` that is not mapped (1) or not accessible (2). |
| `SIGBUS:1:A` | An alignment fault: `sp` as the base of an access and not a multiple of 16 (`SCTLR_EL1.SA0`), an atomic, `ldar` or `stlr` that crosses a 16-byte boundary, or a branch to a `pc` that is not a multiple of 4. For a branch, `pc` is the target, and the link register is already written. |
| `SIGILL:1:A` | `udf #0` at `pc`. |
| `SIGTRAP:1:A` | `brk #0` at `pc` (`out` has `pc = 0x200000000800`). |
| `TIMEOUT` | Never happens. |

`SVC` is the one `end` that is not observed. The kernel acts before anything can be read, so a `svc` is not run:
its `out` is `in` with `pc` at the next instruction (`0x200000000804`), worked out by the recorder.

In the memory and atomic vectors, a fault leaves every register as it was, and a pre-indexed or post-indexed access
does not write the base back. A branch that faults at its target has already written its link register.

## The classes

About 2,000 vectors each, from the seed `20261221`. Each form (one mnemonic at one width) gets an equal
share, and some get more (the ones that set flags, and the divisions). A form begins with the cases chosen
by hand (the carry out of an add, a division by -1), then values at the edges (0, 1, -1, 2^63, 2^63-1,
2^32, ...), then values near the edges and random ones. The registers are picked at random, and an
operand register is sometimes the same as another one, or register 31.

The `integer` and `memory` classes end in a few fixed cases, on top of their 2,000: `sp` plus or minus a number,
a compare with a shifted number, loads and stores at `sp` plus a scaled offset, and a store of `xzr`. They are not
the first of their form, so the sample does not have them.

The `vector` class also ends in fixed cases: each permute (`VectorPermute`) at each lane width, with the
destination apart, equal to either source and to both, and the sources equal, on lanes that can all be told apart.
`verify.py reference` works their answers out itself.

| Class | Vectors | Forms | Constructors |
|---|---|---|---|
| `integer` | 2000 | 90 | `MovZero`, `MovKeep`, `MovNot`, `Mov`, `Alu` and `Alu32` (all 12 operations, with carry), `AluImm`, `AluImm32`, `AluShifted`, `Shift`, `Shift32`, `ShiftImm`, `ShiftImm32`, `Mul`, `Mul32` (multiply, high multiply, divide), `MulAdd`, `MulSub` (and 32), `Bits`, `BitsOn32`, `ZeroExtend`, `SignExtend`, `BitfieldInsert`, `BitfieldExtract`, `ReadThreadPointer`, `WriteThreadPointer` |
| `memory` | 2000 | 44 | `Load`, `Store`, `LoadSigned` (scaled and unscaled offsets, `sp` bases), `LoadIndexed`, `StoreIndexed`, `LoadPair`, `StorePair` (offset, pre and post index), `LoadAcquire`, `StoreRelease`, `LoadFp`, `StoreFp`, `LoadFpIndexed`, `StoreFpIndexed`, `LoadVector`, `StoreVector` (128 bits). 13 stop with a bus error (`sp` not aligned to 16, or `ldar` and `stlr` across 16 bytes) and 43 with a segmentation
fault on an address that is not mapped. Some of the others are not aligned to their size. |
| `atomic` | 2000 | 27 | `Atomic` (add, clear, xor, set, swap, compare and swap) at 8, 16, 32 and 64 bits, 82 vectors each: for compare and swap, about half match (success), a quarter differ in one bit, the rest differ only above the width or are random. `Barrier`, `Nop`, `Pause`. |
| `control` | 2016 | 16 | `Set`, `Select` and `Relative (BranchIf c)` for **every one of the 14 conditions and every one of the 16 settings of NZCV** (672 vectors). `Relative` `Branch`, `BranchLink`, `BranchIfZero`, `BranchIfNonzero`, `LoadAddress`, `LoadPage`, with offsets that land in the code page and offsets at the limits of each form (they fault at the target). `CallIndirect`, `JumpIndirect`, `Ret` with targets in the code page, not aligned, unmapped, and with bits 48 to 63 set. `Syscall` and `SyscallNamed` (16 each, not run: `SVC`), `Undefined`, `Breakpoint`. |
| `float` | 2000 | 48 | `Float` (add, subtract, multiply, divide, max, min, sqrt, abs, negate, the five roundings, `TiesAway` too), `FloatMulAdd`, `FloatCompare`, `IntToFloat`, `IntToFloat32`, `FloatToInt`, `FloatToInt32`, `FloatToFloat`, `FloatMove`, `ToFp`, `FromFp`, in both precisions. The values are zeros, ones, the largest and smallest normal numbers, subnormals, infinities, quiet and signalling NaNs with payloads, the numbers around 2^31, 2^53 and 2^63, and random ones. `fpsr` starts at 0, or now and then with some flags set, and is in `out` when it changed. |
| `vector` | 2000 | 66 | `CountBytes` (`cnt v.8b`) and `AddBytes` (`addv b, v.8b`), on 128-bit registers whose upper half is random and has to be cleared; `MoveVector` and `VectorBits` (`and`, `bic`, `orr`, `eor` on 16 bytes); `VectorLanes` (each operation at each lane width that has it) and `VectorShift` (by the least and the greatest amount, and others). The two halves of their sources differ. |

88 of the 89 constructors of `Instruction` in `assembler/src/instruction.rt` have vectors in `sample/` (30 December
2026). `Prefetch`, a hint, has none yet. `verify.py coverage`
reads that list, so a constructor that is added later fails the run until it has a form in `classes.py`.

## How it works

`record.c` has one page of code and one data area at fixed addresses, and a handler for each signal. A case goes
like this:

1. The harness patches the instruction into the code page and fills the data area.
2. It sends itself `SIGUSR1`. The handler saves the harness's registers, then writes the case's registers, flags,
   `v` registers, FPSR and `tpidr_el0` into the signal frame, with the pc at the instruction. The kernel's
   `sigreturn` then loads all of that.
3. The instruction runs, and then a `brk` word. The `SIGTRAP` handler (or the one of a fault) copies the whole state
   out of its frame, and then writes the harness's saved state into the frame, so that `sigreturn` goes back.

So the state of the machine at the instruction is exactly the case's, flags included, and no instruction is added
to the instruction under test. The handlers run on their own stack, so nothing under `sp` is overwritten. They
use no thread-local state, because `tpidr_el0` is a register that cases write. A timer of one second stops a case
that loops. Around the code page, 272 MiB are mapped and not accessible, so that a branch out of the page is a
fault at its target.

## What is checked

`./run.sh` ends in these, and stops at the first that fails.

- A second run of `classes.py` makes the same cases (`diff`), and a second recording gives the same answers.
- Every case has its vector, which starts with the case's seven fields. No case with `ok` expected stopped, no
  case that was meant to fault ran, none timed out, none wrote outside the window.
- Every constructor of `Instruction` has vectors.
- 86 cases that were worked out by hand from the architecture, before they were run, give exactly the answer
  that was written down, and nothing else in the state differs. Among them: `adds` of -1 and 1 (the sum is 0,
  and N Z C V is 0110), INT_MAX + 1 (1001), INT_MIN + INT_MIN (0111), `subs` of 0 - 1 (1000), `adc` and `sbc`
  with the carry in, `sdiv` of INT_MIN by -1 (INT_MIN, no trap), division by zero (0), `umulh`, shifts by 64
  and more, `clz` of 0, `rev`, `rbit`, `bfi`, `fcvtzs` of a quiet and a signalling NaN (0, and IOC set), of
  +inf, -inf and 2^63 (saturates), of -1.5 (-1, and IXC set), `fcmp` in the four cases, `fadd` of +inf and -inf
  (default NaN, IOC), `fdiv` by zero (DZC), `scvtf` of 2^53+1 (rounds to even), `cnt` and `addv`, `casal` that
  succeeds and one that does not, `casalb` that compares the low byte only, `ldaddal`, `ldclral`, `swpal`, a
  post-indexed `ldp`, a pre-indexed `stp`, `ldrsb`, `str w`, a bus error from a misaligned `sp`, a segmentation
  fault, `b.eq` and `b.hi` taken and not taken, `bl`, `blr`, `ret`, `cbz` of 2^32, `adr`, `adrp`, `svc` (not
  run, and nothing changes but `pc`), `udf`, `brk`, and `mrs tpidr_el0`.
  `verify.py hand` also changes the answer of ten of them, to see that a wrong one is found.
- The 672 vectors of `Set`, `Select` and `Relative (BranchIf c)` agree with the architecture's table of conditions
  (`verify.py reference`), and the 2,000 vectors of the `vector` class with a count of the ones, a sum of bytes, a copy and the
  four bit operations.
- With `--encoding`: `encode inst = word` for the 10,835 distinct instructions of the vectors.

## What the vectors do not say

- **One processor.** `cpu.txt` in the vectors' folder says which: MIDR_EL1 `0x610f0000` (Apple), under Linux 7.0.14,
  with LSE, LSE2 (`uscat`), FlagM, FRINT, and the rest of what it lists. Where the architecture leaves a choice,
  the vectors show this processor's. Cases that the architecture calls unpredictable (`ldp` of the same register
  twice, a written-back base that is also a transferred register) are not made.
- **Alignment is the processor's and the kernel's.** An atomic or an acquire or release access that is not aligned
  is a fault only if it crosses a 16-byte boundary (that is LSE2). `sp` has to be 16-aligned as a base
  (`SCTLR_EL1.SA0`, set by Linux). No ordinary access faulted for alignment, but through `sp`. The model has to
  take these as facts of the platform or leave them free.
- **A branch target with bits set above 47.** A target `0x2a00_2000_0000_0808` runs, with the top byte ignored, and `pc`
  is `0x2000_0000_0808`. A target with bit 48 set faults at that address. These cases have `expect any`, and are in
  `control.tsv`; a check can leave them out.
- **A single thread.** Nothing here says anything about memory ordering: `dmb ish`, `ldar`, `stlr` and the `al`
  atomics are checked as single-thread effects. That is for the threads work.
- **FPCR is 0.** Other rounding modes, flush to zero and default NaN mode are not recorded. The cumulative flags of
  FPSR are (IOC, DZC, OFC, UFC, IXC, IDC), and QC is carried through.
- **`svc` is not run.** What the kernel does with the registers cannot be read before it acts. (Run on this kernel,
  a call that does not exist gave x0 = -38 and changed nothing else.)
- **Not recorded**: the effect of `ldar`'s acquire on later accesses, instruction cache, the exclusive monitor (not
  emitted), SVE, and the instructions that the compiler does not emit.

## For the model

`inst` is what the model steps on, `word` is what the processor ran, and `encoding.sh` says that the two agree. `end`
says what to expect: `ok` is a step, `SVC` is `trapped syscall` at the next instruction, a signal at
`pc = 0x200000000800` is the instruction itself trapping or faulting, and a signal at another `pc` is a branch that
went there (a step with `pc` at the target). FPCR is 0 in every vector.
