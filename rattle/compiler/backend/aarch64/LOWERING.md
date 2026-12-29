# Who lowers x86-64 instructions to AArch64

Three generators write x86-64's instructions and need them as AArch64's: the baseline, the quick one and O3. This says which library does it for each, so that nothing is lowered twice. It was settled on 21 Dec 2026.

| Generator | Writes | Lowered by | Crate |
|---|---|---|---|
| baseline | `assembler::Instruction`, a small x86-64-shaped enum | the emit layer (`lower_instruction`, and `Assembler` with its flag tracker) | `compiler/backend/aarch64/virtual:assembler` |
| quick | `x64::Op`, through its encoder's `words::alu(out, op, width, to, rm)` and the like | `x64_lower` | `compiler/backend/aarch64/lower:x64_lower` |
| O3 | `x64::Op` and `x64::Inst`, from its layout | `x64_lower` | the same |

`x64_lower` is the shared library. It takes `x64::Op`, which is x86-64's own instruction type, the one that quick's and O3's contracts already name, so it covers every form that either writes, and it has what they both need: the flags carried across labels, an exact refusal for what AArch64 can't do, and a reference that checks it on a core. The emit layer is the baseline's, with its 68,617 vectors (`baseline/tests/lowering/run.sh`) and its own specs, and stays that. The two don't call each other and agree on the registers by PORT.md. A change to one's register map is a change to the other's, and `tests/` of each checks its own.

`x64_lower` depends on `a64_assembler`, `x64` and `machine` only, not on the emit layer.

## The API of `x64_lower`

One `Lower` for each function, which walks the code in order.

- `Lower::new() -> Lower`, `state() -> State`, `set_state(State)`, `forget()`.
- `Lower::op(&mut self, asm: &mut a64_assembler::Assembler, op: &x64::Op, wanted: bool) -> Result<(), Refusal>`. `wanted` says that the flags that the instruction leaves are read: false lets the lowering skip them.
- `Lower::inst(&mut self, asm, inst: &x64::Inst, wanted) -> Result<(), Refusal>` for `Ret`, `Ud2`, `Pause`, an indirect jump or call and `Sync`. `Jmp`, `Jcc`, `Call`, `LeaRip`, `Push` and `Pop` name a label, a symbol or the stack, which the caller writes.
- `Lower::test(&self, cond: x64::Cond) -> Result<Test, Refusal>` and `Lower::branch(&self, asm, cond, to: Label) -> Result<(), Refusal>`: the AArch64 test that holds where x86-64's does, as the flags are. `x64_lower::{branch, set, select}` write a `Test` as a jump, a `cset` or a `csel`.
- At a label, `set_state(a.join(b))` over the states at each jump to it and at the instruction before it, if that falls through. A label that is only reached by a table or a call has `State::unknown()`. `State::after(op, wanted)` gives what an instruction leaves without writing it.
- `Refusal { why: Why }`. A refusal leaves part of the instruction written: drop the function's code, and let the baseline compile it. `Why::name()` is for the counts of a sweep.
- `real(x64::Reg) -> Register`, `fp`, `load_word`, `add_offset`, `reach` and the scratch registers (`SCRATCH` and `ADDRESS` are `x16` and `x17`, `LEFT` and `SPARE` are `x15` and `x14`) are exported. Nothing writes `v8` to `v15`.

A refusal is a value here. In the emit layer it is `Err(Unfaithful)` of `try_emit`, and a panic of `emit`. A generator that uses `x64_lower` never panics for one.

## What quick does

`a64_encode` (`quick/encode`) is quick's encoder shell, not a lowering library. It keeps what is quick's: the label and jump table, the sizes of jumps, the out-of-line code, the routes, the jump tables, the relocations, the frame's saves, the stack check, and the `Rm`, register and operator numbers that `emit/` passes. For each instruction it builds the `x64::Op` that its x86-64 spec already names (`words::alu` is `Op::Alu`, and so on), and gives it to a `Lower` that it holds with the function's assembler. At a label it joins the states, and for a jump it asks `Lower::test`. Where `Lower` refuses, `finish` gives `None`, and the baseline generator compiles the function.

What `a64_encode` writes natively today for an instruction that `x64_lower` lowers is dropped when the same case is in `x64_lower`'s tests. If `x64_lower` lacks one that quick needs, it is added there, with a case in its reference test. If it is quick's alone, such as a jump table, it stays in `a64_encode`.

## Rules

- A new form goes in the library that its generator uses, with a case in that library's tests: `baseline/tests/lowering` for the emit layer, `lower/tests` for `x64_lower`. A difference from x86-64's meaning is a line in the emit layer's `DELTAS.md`, or a `Why` in `x64_lower`.
- Whoever writes an AArch64 instruction themselves, beside these, adds a line to `baseline/NATIVE.md`, or to the like file of their crate.

## A possible later gain

A call that passes `u128` values copies them a word at a time. `ldp`/`stp` in the baseline's `copy_unrolled` would save about 280 bytes per such call (estimated), and needs a pair instruction in `virtual` (its type, `lower.rt`, specs and theory, with a second scratch register) or a native fragment, a twin of `CopyFrom`, and a 16-byte case in `run_unrolled` and `CopyRest`.

## Quick scalar ordering

Quick's writer uses `Assembler::try_emit_ordered` for individual virtual
instructions. Direct integer loads and stores, including memory moves,
extensions, constant stores and indexed variants, use acquire or release
when aligned and a DMB ISH on each side when misaligned. X16 tests the
address without altering flags, X17 holds computed addresses and X15
can hold immediate data or a copy of SP. The branch targets are local to
the emitted sequence. A bare SP relies on ABI alignment. The fence path
does not promise atomicity. The ordered accesses make the code larger:
`flat_corpus` went from 2,415,180 to 5,430,916 bytes from MIR and from 2,107,516
to 4,841,792 from code, and the usual build of `specialized_floor` from 47,636 to
134,320 bytes (measured on the commit that introduced them and on its parent), so
these tests have their own expected output for this generator. See [the scope and checks](../../../../arm64-evidence/ow/ordering/ordered.md).
