# o3_emit on AArch64

The twin of [`codegen/optimizing/emit`](../../../codegen/optimizing/emit), with its crate name and public items (`emit`, `Tables`, `Refused`, `Declined`). Its proofs (`aarch64/proofs/o3_emit`) aren't complete: they rest on contracts of [`assemble`](../assemble) that aren't proved. [`../README.md`](../README.md) has the way of the O3 twins.

`emit` runs layout, checks that the passes were told the truth about each call (`convention.rt`), checks the items (`scan.rt`), writes the lines (`rewrite.rt`), assembles them (`encode.rt`), and puts the pool after the code and lists the references (`relocate.rt`). Low's registers are x86-64's numbers, so `convention.rt` and `scan.rt` are as they are there: the reserved `r14` and `r15` are `x28` and `x27`.

## What is not here

x86-64's `delay`, `plan`, `base`, `stack`, `shift` and `pieces` choose where the stack pointer stands in each stretch of a function, turn stores and loads at the frame into `push` and `pop`, move `rsp` to let an access reach under it, and base the frame on `rbp`. They are there for the return address on the stack and the red zone. On AArch64 `Enter` makes the frame, `sp` stays where it is until `Leave`, and the return address is in `x30`. So `Refused` is always false, and the only plan is the check at the entry (`plan.rt`).

## The stack check

A function checks as it starts if its frame is over 3072 bytes or it calls something that comes back. The check is written before its first item, so before `Enter` lowers `sp`:

```
Lea rax, [rsp - size]      sub x9, sp, #size
Alu Cmp rax, r15           cmp x9, x27
Jcc L -> Runtime::Overflow b.ge .+8; b Overflow
```

`size` is `Code::frame`, how far `Enter` lowers `sp`. A frame of 2 GiB or more is refused (`Declined::Convention`).

## How a line waits for a place

`relocate` checks the words before it lists or fills them, so that a spelling that differs from this one is refused (`Declined::Assemble`), not linked wrong. The assembler (`../assemble`) writes the distance or the address at zero.

| Line | Item the assembler gets | Words | Filled in or listed |
|---|---|---|---|
| `CallTo` | `Inst::Call { by: 0 }` | `bl` | `Branch26` at the word |
| `JumpTo` | `Inst::Jmp { to: Near 0 }` | `b` | `Branch26` at the word |
| `BranchTo` | `Inst::Jcc { cond, to: Near 0 }` | `b.<not cond> .+8; b` | `Branch26` at the second word |
| `AddressOf` of a symbol | `Inst::LeaRip { dst, disp: 0 }` | `adrp; add` | `Page21` at the first, `Low12` at the second |
| `AddressOf` the pool | `Item::Address { dst, at: 0 }` | `adr` | its 21 bits, here |

The linker's veneer (`object/src/stubs.rt`) takes a `Branch26` past 128 MiB, so a call needs nothing more. The pool is after the code at a multiple of 16, filled with `machine_constants::PADDING`. The code takes its address to be 16 bytes before its first constant. It is reached by `adr`, which holds a distance and not a page, so it needs no address that the code will have. A pool more than 1 MiB from its `adr` is refused.

## Targets in line

| Target | Spelling |
|---|---|
| `ReleaseStore(w)` | `Item::StoreRelease { w, rdi, rsi }`, which is `stlr`. It keeps `rsi`, as x86-64's store does. |
| `ThreadOffset` | `mov rax, r14`, which is `x9 = x28` |
| `Pause` | `Inst::Pause`, which is `yield` |
| `Code`, `Descriptor` | `blr x6`, or `ldur x9, [x6, #-8]; blr x9` |

## Tests

`src/tests.rt` runs under `rattle_test` (`o3_emit_run`) with Bazel. It builds lines from items and a graph, and relocates them over words that GNU `as` wrote for the same instructions.

`tests/` is the end-to-end test (`o3_emit_tests`, a `printing_test`), after the x86-64 one in `codegen/optimizing/emit/tests`. It emits six small functions through the twins of layout and the assembler, and prints for each how many stack checks it has, whether the check is first (`sub x9, sp, #n; cmp x9, x27`), and how many `Branch26`s it lists, to the callee and to the runtime's overflow. The check is the only thing it looks at that emit writes: what layout and the assembler write between them is theirs.

To run `src/tests.rt` without Bazel, copy the crate's sources into a binary crate whose `main` calls each test, compile it and every crate below it with `rattle-check`'s steps, and link the objects with `rattle link`. The twins share their crate names with the x86-64 crates, and `rattle-check` keeps its files by name, so do it in a tree of your own, such as the one that `o3-map/o3check.sh --overlay` makes.
