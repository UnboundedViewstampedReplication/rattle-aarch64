# A finite, ordered AArch64 fragment

This is an isolated proof variant. It imports the port's instruction
semantics and encoder. The published runtime and its prior proofs are
unchanged. In particular the [Linux source](../../../../rattle/compiler/backend/aarch64/runtime/src/linux.rt)
currently emits SVC without the pair of barriers, and
[the synchronization lowerer](../../../../rattle/compiler/backend/aarch64/lower/src/sync.rt)
emits CASAL without this guard. **These results do not authorize a
weak-memory claim for the published compiler.**

## Reproduce

From the repository root in an isolated AArch64 Linux checkout, build
`antt` from the tree and put it on PATH. The CLI uses the native natural,
character and string extensions listed in the manifest.

```sh
(cd rattle && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
cd arm64-evidence/ow/ordering/fragment
antt check --no-cache -j 3 src
python3 -B negative.py
out=$(mktemp -d)
python3 -B words.py "$out"
(cd "$out" && sh run.sh)
```

[Fresh check](check.txt) covers 84 declarations with zero holes.
[Four negative checks](negative.txt) take away either barrier or the guard,
or switch the register controlling the guard. Each must fail type checking
at the corresponding emitted-word equality. These are mutation checks of
the lowering. See the [herd7 experiments](../LITMUS.md) for independent
ordering controls.

After checking the claims, `words.py` extracts their right-hand word lists
and feeds those exact words to GNU assembly via `.inst`. It uses GCC for
the surrounding driver. [LinuxKit 4 KiB](linux4096.txt) and
[QEMU TCG 64 KiB](linux65536.txt) ran the same executable. Both exercised
the two branch directions, CAS success and failure, a pipe transfer via
the fenced SVC path and a refused read with EBADF. See
[the runtime experiments](../THREADS.md) for processor and guest details.
The tests cannot establish that an allowed execution is impossible.

## What was proved

* **OW17 and OW28.** [Regions](src/Regions.antt) assigns ownership to
  individual bytes. Two private accesses admitted for different threads
  cannot overlap, even at their last byte. The same holds for a private
  access and a public four-byte wait word. A synchronous kernel lease
  excludes both private accesses and wait words from the loaned bytes.
  If even one touched byte is public, legal lowering must select LDAR or
  STLR, with natural alignment and nonwrapping bounds. The
  [instruction lemmas](../atomic/README.md) cover execution and alignment
  faults. This result needs an ownership certificate at each access. It
  does not derive certificates for all reached states of the Linux process.
* **OW29.** [Lower](src/Lower.antt) and [Bridge](src/Bridge.antt) place a
  CBZ of the expected operand immediately before CASAL. Both branches
  preserve that word and reach the comparison. Success and failure use
  the instruction proofs, including preservation of memory on a miss.
  The service path is DMB ISH, SVC, DMB ISH on return. A synchronous call
  takes the private buffer exclusively, may transfer a bounded prefix,
  leaves the other bytes unchanged and returns the owner map pointwise.
  The rank arguments require the machine to honor the control dependency
  and the barriers across a returning call. No claim concerns DMA,
  asynchronous kernels or arbitrary kernel implementations.
* **OW34.** [History](src/History.antt) gives each externally visible
  action a thread, program position and positive serialization rank. A read
  must identify an earlier write to the same whole cell or the initial
  state, with no younger intervening write. An atomic operation observes
  the prior cell and contributes a single write. A failed CAS reads only.
  [Order](src/Order.antt) requires a chain of consecutive positions for
  each thread. Its edge cases cover acquire, release, release followed
  by strong acquire, full atomics and service barriers. The
  `no_stale_message` lemma excludes reading a published flag followed
  by the initial data word. Its hypotheses place the flag write in the
  observed past and impose coherence on the initial source.
* **OW35.** `Order.simulation` derives program order for all position
  pairs by induction over consecutive edges. For each read,
  `History.replay_read` proves by induction that the witness equals
  the value obtained by replaying the past writes. `History.replay`
  lifts this to any finite trace of these cell actions, including waits,
  send and receive. [Example](src/Example.antt) supplies a nonempty
  witness with every premise proved.

The simulation starts with a ranked finite execution satisfying those
edge and source conditions. Natural cell numbers stand for disjoint
whole cells. The proof assumes an indivisible projection for each public
action and contracts a fenced service to a boundary. It does not derive
that projection or a ranking from all executions admitted by
`aarch64.cat`, or link it to all MIR traces. The strong acquire here is
LDAR. RCpc loads, mixed-size overlap, unaligned fallbacks and escaped
private frame addresses are outside this model. There is no fairness,
termination or progress conclusion.
