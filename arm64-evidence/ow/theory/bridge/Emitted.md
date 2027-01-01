# OW35 replay of emitted byte operations

[Emitted.antt](Emitted.antt) instantiates [WordBridge](WordBridge.antt)
with the five distinct memory and barrier words below. The base and data
registers come from the emitted words. W names the low 32 bits of X.

| Receipt | Word | Instruction |
| --- | --- | --- |
| [OW28 load1](../../ordering/emission/result.txt) | `08dffc01` | `ldarb w1, [x0]` |
| OW28 store1 | `089ffc01` | `stlrb w1, [x0]` |
| [OW29 quick1 and based1](../../services/proof/cas/emission/result.txt) | `08f0fc02` | `casalb w16, w2, [x0]` |
| OW29 indexed1 | `08e9fe22` | `casalb w9, w2, [x17]` |
| OW28 wider fallback paths | `d5033bbf` | `dmb ish` |

For each form, `decoded` proves that the production decoder returns the
specified instruction. `ready` discharges the stack, address alignment
and ordering conditions for every state. Neither base is SP. Every byte
address is aligned and neither CAS result is discarded. The barrier's
frame uses X0 as a placeholder with no memory access.

`Selected tr code n` requires the event to equal the frame built from
one of those forms and its register state, and the plan to select that
frame at the thread's current prefix. `issued tr code n` derives
`WordBridge.Issued` without any decoder or readiness premise.
`replay` gives the same per-event execution and memory effects and
ordered simulation as `WordBridge.replay`, for arbitrary finite traces
of those forms with byte-valued initial memory and an allowed graph.

The trace supplies register states, memory snapshots, threads, read
sources and coherence positions. This corollary does not derive the
trace from a whole binary, connect successive register states, or model
the address setup, CBZ guard or wider data operations as extra events.
The [guarded CAS proof](../../services/proof/cas/README.md) handles
instruction-level control flow separately.

## Check

Use a private Linux `rattle/` view prepared by [view.sh](../view.sh)
and [allowed.sh](../allowed.sh). From that directory run

```sh
ANTT=/path/to/antt bash /path/to/arm64-evidence/ow/theory/bridge/emitted.sh
```

The script verifies the recorded probe listings against their expected
files, compares the five constants to the corresponding instruction
positions, and checks every fallback barrier. It then copies both modules
into the private proof view and checks only Emitted. The [receipt](emitted.txt)
includes the checker, module and probe receipt hashes. AnTT admitted
all 11 declarations without holes and trusted all 147 cached imports.
