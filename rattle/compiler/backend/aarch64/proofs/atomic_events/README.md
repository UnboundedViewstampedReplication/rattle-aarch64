# The memory events of the atomic operations, Quick and O3

```sh
rattle/compiler/backend/aarch64/proofs/atomic_events/check.sh
```

`specs/Table.antt` says, for each operation, which memory events the words make that the generator writes for
it. The list is complete: every other word of those instructions only computes in registers or branches. The
widths are 1, 2, 4 and 8 bytes. `check.sh` checks the theorems, then changes one width and one order and
expects the checker to refuse both.

| Operation | Words | Events |
| --- | --- | --- |
| load | `ldar` (O3, at an index: the address first) | one load, acquiring |
| store | `stlr` | one store, releasing |
| swap | `swpal` | one swap, both |
| fetch and add | `ldaddal` | one addition, both |
| compare-exchange | `casal` | one compare-exchange, both, when it fails too |
| fence | `swpalb` of a byte of the frame | one swap of one byte, both |

There is no loop of exclusive accesses and no helper call, so there is one list for each operation, not one
for each attempt. The program's fence is not `dmb`: the lowering that Quick and O3 share makes it a swap of a
byte that nothing else names.

**Where the chain starts.** The theorems begin at the virtual instruction. That the generators write that
instruction for the program's operation is what their own proofs and contracts say: the shared lowering's
contracts in `intrinsic/atomic.rt`, the `Atomic` rows that O3's assembler guarantees, `Settled.antt` for O3's
releasing store, and the encoder's `after_sync` and `after_store_release` for Quick. They are not composed
into one theorem here.

**Not covered.** The instructions before the access that fetch Quick's operands, from registers or the own
frame. The acquire and release of an instruction are read off its kind: the model of the processor gives an
access no order, so this says nothing about what other threads see. The baseline generator is not in this
table.
