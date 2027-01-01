# OW29. Linux handoff and guarded compare exchange

The changes apply to the unproved AArch64 Linux and libc profiles and
to Quick and O3 sync lowering. The proof-producing Linux object and
baseline lowering retain their original instruction layouts.

| Part | Result | Evidence |
| --- | --- | --- |
| 1 | Bound the read count and received prefix by the requested capacity | [MIR and machine](handoff/README.md) |
| 2 | Derive the number of bytes sent and the write bound | [Write](handoff/src/Lib.antt) |
| 3 | Preserve CASAL outcomes, operands and faults with a branch on the expected register | [A64 steps](cas/README.md) |
| 4 | Reject a missing fence and the wrong guard register in both profiles | [Isolated controls](../../ordering/variant/README.md) |
| 5 | Relate the fenced trap, suspended PC and return to the original sequence and derive barrier edges | [Fence proof](fences/README.md) |
| 6 | Derive a one-buffer transfer with a pin, caller drain, actual copy and release | [Thread process](../../theory/bridge/Service.md) |
| 7 | Insert the control dependency on the expected operand for four widths | [Quick and O3 entries](cas/emission/README.md) |
| 8 | Bracket runtime traps and guard slot CASAL, including branches into those sites | [Runtime pass](../../../../rattle/compiler/backend/aarch64/runtime/src/ordered.rt) |
| 9 | Compare all generated words and relocations with each original object | [Object comparison](runtime/README.md) |

The two models have separate statements. The ARM ordering graph needs
program order on represented events. It has no kernel. The thread
process proof exhibits a successful noninterfering read or write with
a matching Linux reply. The guard preserves the dependency even when
the compare fails. The instruction checks use a staged compiler and a
native harness with a stand-in object crate. They do not prove execution
of an arbitrary emitted binary. The local AnTT receipts disclose cached
imports and declaration groups. The negative tests are the earlier
isolated experiment and are not a new guest run.
