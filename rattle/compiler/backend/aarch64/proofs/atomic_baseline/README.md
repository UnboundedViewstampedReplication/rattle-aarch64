# The memory events of the atomic operations, baseline

```sh
rattle/compiler/backend/aarch64/proofs/atomic_baseline/check.sh
```

`specs/Table.antt` shows, for each operation, that the code of the refinement specification `Operate` is a
short list of virtual instructions, and which memory events their words make. The generator is proved to
write that code. `check.sh` checks the theorems, then changes one width and one order and expects the checker
to refuse both.

| Operation | Words | Events |
| --- | --- | --- |
| load | `ldar`; sequentially consistent: `dmb ish` before it | one load, acquiring; after a barrier |
| store, swap | a move and `swpal` | one swap, both |
| fetch and add | a move and `ldaddal` | one addition, both |
| compare-exchange | a move and `casal` | one compare-exchange, both |
| fence | `dmb ish`, a move and `ldaddalb` of a byte of the frame | a barrier and one addition of one byte |

The program's fence has one access more than its barrier: the update of the thread's own byte.

**Not covered.** Operands are loaded from the frame before these instructions and the answer is stored after
them, both plain accesses of the thread's own slots. Other `fetch` operations (a retried `casal` after a plain
first load, `sub` with a multiplication) are not in the table. The order of an access is read off its kind:
the model of the processor gives it none, so this says nothing about what other threads see.
