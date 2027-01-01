# `codegen/optimizing/emission/bytes` for AArch64

Every file here is new or restated: a line's effect is x86-64's on its core, and the chip runs the
virtual instruction that stands for it. `proofs/o3_bytes` checks them (`--define=a64_logic=on`).

## Where the statements differ from x86-64's

| Statement | Difference | The consumer has it from |
|---|---|---|
| `Comes`, `Goes`, `Syncs` | each later state is handed that its bytes are below 256 | `IsSane.has_bytes` (`codegen/common/interface/specs/Frame.antt`), `IsWellFormed.has_bytes` (`refinement/function/src/Agreement.antt`) |
| `From` | `Permits`: what the x86-64 core may access, the rights cover, below 2^48 | `may_read` (`codegen/common/interface/specs/Lowered.antt`): `is_readable` covers the image's bytes, so code too |
| `Syncs` | the lowering has steps under no rights before and after the access | `Follows.lowers_once`; memory may change at the access and after it |
| `Syncs` | the access ends at or below 2^48 | `IsWellFormed.is_mapped` |
| `ItemBehaves` of `Inst.Sync` | `Syncs` alone, no `From`: a locked operation has no access under plain rights | x86-64's consumer runs atomics by `Syncs` |
| `Makes` | an atomic load reads its width, not 8 bytes | `exec` of `Inst.Sync`: `ldar` reads what is loaded |
| `Cleared` in `Waits` | the register that a narrow `xchg`, `xadd` or `cmpxchg` writes is below `256 ^ width` | the `movzx` or `mov` that layout puts before (`o3/layout`, `through_rax`) |
| `ItemBehaves` of `StoreRelease` | it has an effect only at an aligned address (`stlr` faults elsewhere), and it says where its one access is (`Releases`) | the consumer's aligned access of a release store |
| `LineText` of `Enter` and `Leave` | not virtual instructions: the text has the A64 words, for a frame of more than 0 bytes | `Laid.opens` and `Frees` (`codegen/optimizing/x86/theory/layout/specs/Laid.antt`) |
| `Reloaded` | the word's address wraps at 2^64, as x86-64's `pop` does | |
| `From`, `Syncs` | virtual's link register is kept (but by `Call`, `CallVia` and `Leave` with a link) | the line's proof |

## What is covered

The crate's theorem is not there yet: a green `o3_bytes_test` says that the lemmas below check, not that
the bytes that O3 writes are proved.

| Lines of `x64_asm` | Covered by |
|---|---|
| `mov` and `mov32` of registers, `movzx` from 8 or 16 bits, constants, `lea` with an offset, `cmov`, `set`, `shl` and `shr`, two-operand `imul`, `cqo` | `Moves.covers` |
| `add`, `sub`, `and`, `or`, `xor`, `cmp`, `adc`, `sbb`: 64 bits, into a register, from a register or a number | `Alu.covers` |
| loads, sign-extending loads and stores of a register; `add` and `cmp` from memory, 64 bits | `Memory.memory_covered` |
| a move, a load and a store of a vector register, `pshufd` with the order 228, which is a move, and `andps`, `andnps`, `orps` and `xorps` of registers | `Vectors.vectors_behave` |
| moves between a general and a vector register, a move of a float, `ucomis` | `Floats.floats_covers` |
| `Inst.Sync`: atomic loads, `xchg`, `xadd`, `cmpxchg` of every width | `Atomics.atomics` |
| `pause`, the release store | `Atomics.pauses`, `Atomics.releases` |
| `Jmp`, `Call`, `CallVia`, `Tail`, `ret`, `Enter`, `Leave` | `Jumps` (`jmp_behaves`, `call_behaves`, `tail_behaves`, `ret_behaves`, `enter_behaves`, `leave_behaves`) |

Proved for single lines, in no `Covers` lemma yet: a conditional jump (`Single.branches_behaves`), an
acquiring load (`Accesses.acquires_syncs`), the address of a label and a jump through a register
(`Dispatch`).

Not covered: every other `Item.Inst` (among them `sar`, shifts and `or`/`xor` whose flags nothing
reads, `div`, `idiv`, the other widths, float arithmetic, the other vector instructions), and the items
`AddrOf`, `Entry` and `Address`,
whose statements are in `specs/Behaves.antt` without proofs.

## Open

- Virtual's flags after `add` promise `Carry` and `NoCarry` only (`is_known`), though AArch64's `Z`,
  `N` and `V` are x86-64's `ZF`, `SF` and `OF`. So no test of zero or sign after `add`, and none where
  an `add` and a `cmp` meet at a label.
- A line whose flags nothing reads owes none (`Owed`, after `Setter.nothing`). No unit ends an
  `or`, `xor` or a shift there yet, except the unit of `xor`.
- A switch's row load: virtual's `CanExecute (LoadIndexed _ _ _)` is empty.
- Loading from the object's bytes.
