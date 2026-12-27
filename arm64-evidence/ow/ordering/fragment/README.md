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

[Fresh check](check.txt) covers 214 declarations with zero holes.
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
  faults. [Schedule.safe and Schedule.ordered](src/Schedule.antt) lift
  these facts to arbitrary finite typed interleavings within a single
  ownership epoch. If two threads touch even one common byte, both
  actions must emit an aligned ordered instruction, guarded comparison
  or fenced wait. A private access or loaned buffer cannot participate.
  This result needs an ownership certificate at each access. It does
  not derive certificates for all reached states of the Linux process.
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

## Constructing the replay without ranks

The stronger result [Linear.simulate](src/Linear.antt) starts with
an unordered list of distinct events and a decidable local edge relation.
It ignores the rank fields used by the earlier proof.

1. [DAG.sort](src/DAG.antt) takes a uniform bound on the length of a walk
   in that finite graph. This is the acyclicity premise. It follows
   outgoing edges until finding a sink, removes that occurrence, and
   recurses on a strictly shorter list. The result is a permutation,
   with every edge pointing from an earlier to a later event.
2. [Replay.construct](src/Replay.antt) uses the local reads-from,
   coherence and from-read relations. An initial read must precede every
   other write to that cell. Otherwise a matching writer precedes the
   reader and all competing writes precede that writer or follow the
   reader. An RMW's own write is exempt. Removing a sink preserves every
   predecessor the remaining reads need. Induction proves that replay
   of this permutation returns each claimed value.
3. [Linear](src/Linear.antt) derives positions in the output order.
   Adjacent visible instructions have edges for the stated architectural
   reasons. Chains of such steps preserve all program-order pairs.
   The same argument excludes stale message passing without preassigned
   ranks. [Unranked.certified](src/Unranked.antt) supplies a nonempty
   example. Both input rank fields are zero and the replay must reorder
   a producer and its consumer.

## From typed instructions to cell events

[Project.sound](src/Project.antt) projects the actual machine samples
into graph nodes. It checks ordinary, acquire and release steps against
the memory instruction semantics. For guarded CAS it uses the operand
comparison to choose a read plus write on success or a read alone on a
miss. For services it checks the surrounding fences and trap, then uses
the supplied kernel outcome. A failed transfer projects a boundary, and
a completed transfer projects one word from the corresponding state.
Private operations stay out of the public history.

[Typed.run](src/Typed.antt) obtains the event list by that projection.
For arbitrary legal samples it proves the instruction explanations,
bytewise non-conflict and ordered lowering for overlapping operations,
then constructs the permutation and sequential replay of that very
event list. [Shared.certified](src/Shared.antt) supplies every premise
for two different threads. One stores 17 at address 65536 through X1.
The other loads the same eight bytes into X2. The only required graph
edge is the read's source. Both initial rank fields are zero.

The result needs a fixed byte partition, an ownership certificate for
each instruction, register operands fitting the written lanes, and the
machine snapshots, service results, positions and local graph facts.
A projected service covers one whole cell. Silent private storage cannot
alias even a same-thread projected service within an epoch. Snapshots
are inputs to the instruction proofs. Proving that every reached process
supplies them in succession is a separate obligation.

The proof does not derive these certificates or acyclicity for every
execution admitted by `aarch64.cat`, or link them to all MIR traces. The
strong acquire here is LDAR. RCpc loads, mixed-size overlap, unaligned
fallbacks and escaped private frame addresses are outside this model.
There is no fairness, termination or progress conclusion.
