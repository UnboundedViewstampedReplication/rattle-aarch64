# OW35. From instruction words to ordered byte operations

[WordBridge.antt](WordBridge.antt) connects the production AArch64 decoder,
access classifier and executor to [Allowed.simulate](../Allowed.antt).
It shares the simulation with [Written.inc](../Written.inc). The two proofs
have different input languages. This one takes instruction words and
pre-states. It does not derive them from the interpreter in Written.

## Nine checks

| Part | Statement | Evidence |
| --- | --- | --- |
| 1 | Classify the last effect of a strong byte operation, including CAS success and failure, and derive the program-order edges | [Allowed](../Allowed.antt) |
| 2 | Turn a finite allowed graph into an ordered run with identical operation counts and load histories | [Simulation](../README.md#ow35-a-multithreaded-case-of-writtensuffices) |
| 3 | Decode the selected instruction and classify its access | [Issued and Accounts](WordBridge.antt) |
| 4 | Run the actual ISA step and match its effect at every byte | [Replay](WordBridge.antt) |
| 5 | Discharge decoding and readiness for the five word forms in the compiler probes | [Compiler cases](Emitted.md) |
| 6 | Derive the memory at a service boundary with every queue empty | [Boundary](Joined.antt) |
| 7 | Copy the received prefix on a successful read while preserving other bytes | [Read](Joined.antt) |
| 8 | Send the selected bytes on a write and preserve the original RAM | [Write](Joined.antt) |
| 9 | Derive the request and reply trace, caller queue, copying pin and final RAM for either call | [Handoff](Service.md) and [composition](Joined.antt) |

## What replay proves

A `Plan` sees a thread, the number of its preceding operations and its
preceding load results. It chooses a frame or stops. A `Trace` supplies
the finite event count, threads, frames, memory before each event,
read sources and coherence positions. The graph takes its address and
operands from the frame and reads its old byte from that event's memory.

For each live event, `Issued` requires that the plan chose this frame,
the production decoder accepts its instruction word and the relevant
stack, alignment and ordering checks hold. The instruction classes are
LDARB, STLRB, DMB ISH and the acquire-release byte forms of fetch-add,
fetch-clear, fetch-XOR, fetch-set, swap and compare-exchange. Addresses
use the base register at offset zero. The result register of a modifying
instruction must retain acquire ordering. For compare-exchange this is
the expected-value register. The file also proves decoding directly
for one word each of LDARB, STLRB, CASALB and DMB ISH.

Under those premises, byte-valued initial memory and
[IsAllowed](../../../../rattle/compiler/backend/aarch64/proofs/apart/specs/Suffices.antt),
`replay` proves both of the following.

* `Accounts` identifies the production access and instruction step for
  each event. At **every** address, the resulting memory agrees with
  applying the graph's `written` effect to the event's pre-state.
  A failed comparison contributes a read and leaves all bytes unchanged.
* `SameAs` supplies an ordered run of the projected program with the
  same per-thread operation counts and load histories. All buffers end
  empty. Each final byte is the last coherence-ordered store or, if
  untouched, its initial value.

## At the service boundary

[Joined](Joined.antt) computes `final_bytes` by scanning the finite graph
for the greatest coherence position at each address. This is separate
from the enumeration order. Failed comparisons do not supply stores.
A byte with no writer retains its initial value.

The ordered replay drains every queue, so every thread sees that same
memory. Use `Joined.emitted` for the five concrete compiler cases
or `Joined.prefix` for any supported instruction satisfying `Issued`.
The resulting `Prefix` is the input to `then_read` or `then_write`.
The service proof uses the replay's actual memory at entry. It supplies the steps through the answered state, including
the pin during copying and the caller's unpinned state afterwards.
The new trace appends the outgoing request and matching reply.
The amount returned by a read may be smaller than the received chunk.
The entire chunk is copied. A write sends bytes from the computed
memory and leaves that memory intact.

## Assumptions

The graph must already satisfy the model's read-source, coherence,
acyclicity and atomicity rules. Stores and read-modify-write operations
project to empty dependency lists. The proof uses the strong ordering
edges from Allowed and does not establish a general dependency analysis.
This finite result needs no fairness, termination or progress
assumption. The proof does not fetch
the words from an ELF, connect successive register or memory states,
or show that a production trace meets the graph premises. The bridge
does not cover plain or wider accesses or thread creation. Memory joins
the two models. The host still supplies the ready registers, the service
classification and a legal reply under [these assumptions](Service.md).
The resulting schedule includes a single uninterrupted service, with
no competing kernel action or claim of progress. This is a thread
process result. It does not derive the full Linux machine from an ELF.

## Development check

The [receipt](word.txt) records the checker and module SHA-256 digests
and AnTT output on Linux AArch64. Of 35 admitted declaration groups,
27 came from cache along with all 146 imported modules. There were
zero holes and zero rejections. Native extensions were enabled. This
result is excluded from empty-cache counts.

[The emitted cases](emitted.txt) record a match to both compiler probes.
[The combined check](joined.txt) binds the service proof and instruction
proofs by SHA-256. It admitted 21 declarations with zero holes or
rejections, reusing 196 whole imported modules and part of one more.
These checks use the normal AnTT cache. To reproduce
in a disposable view, use the [parent prerequisites](../README.md#reproduce)
and set `ANTT` to an absolute executable path. The following commands
check only the emitted cases and the combined theorem. For WordBridge
alone, run [check.sh](check.sh) after `allowed.sh`.

```sh
set -eu
work=$(mktemp -d)
git archive HEAD rattle antt/lib antt/port antt/third_party x86-model \
    arm64-evidence/ow | tar -xf - -C "$work"
(
    cd "$work/rattle"
    export LC_ALL=C
    theory=../arm64-evidence/ow/theory
    bash bootstrap/mounts/generate.sh
    python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
    bash "$theory/view.sh"
    bash "$theory/allowed.sh"
    bash "$theory/bridge/emitted.sh"
    bash "$theory/bridge/joined.sh"
)
```

The cache hit counts can vary. The view and generated sources remain
under `$work` for inspection.
