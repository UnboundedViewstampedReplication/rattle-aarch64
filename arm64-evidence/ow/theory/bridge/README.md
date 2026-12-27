# OW35. From instruction words to ordered byte operations

[WordBridge.antt](WordBridge.antt) connects the production AArch64 decoder,
access classifier and executor to [Allowed.simulate](../Allowed.antt).
It shares the simulation with [Written.inc](../Written.inc). The two proofs
have different input languages. This one takes instruction words and
pre-states. It does not derive them from the interpreter in Written.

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

## Boundary

The graph must already satisfy the model's read-source, coherence,
acyclicity and atomicity rules. Stores and read-modify-write operations
project to empty dependency lists. The proof uses the strong ordering
edges from Allowed and does not establish a general dependency analysis.
This finite result needs no fairness, termination or progress assumption. The proof does not fetch
the words from an ELF, connect successive register or memory states,
or show that a production trace meets the graph premises. Plain and
wider accesses, Linux calls, kernel memory transfers and thread creation
remain outside this model. The proof leaves open the Linux transition and
snapshot obligations of [Samples.process](../Samples.antt).

## Development check

The [receipt](word.txt) records the checker and module SHA-256 digests
and AnTT output on Linux AArch64. Of 35 admitted declaration groups,
27 came from cache along with all 146 imported modules. There were
zero holes and zero rejections. Native extensions were enabled. This
result is excluded from empty-cache counts.

[check.sh](check.sh) checks WordBridge alone in a disposable mounted
view. From the repository root on Linux with the
[parent prerequisites](../README.md#reproduce) and `ANTT` set to an
absolute executable path, prepare that view and run the check.

```sh
set -eu
work=$(mktemp -d)
git archive HEAD rattle antt/lib antt/port antt/third_party x86-model \
    arm64-evidence/ow/theory | tar -xf - -C "$work"
(
    cd "$work/rattle"
    export LC_ALL=C
    theory=../arm64-evidence/ow/theory
    bash bootstrap/mounts/generate.sh
    python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
    bash "$theory/view.sh"
    bash "$theory/allowed.sh"
    bash "$theory/bridge/check.sh"
)
```

The cache hit counts can vary. The view and generated sources remain
under `$work` for inspection.
