# Separation for the next accesses of a running program

[at_prefix](src/Lib.antt) takes a safe source, prepared initial state,
empty initial store buffers and any finite production process path
ending in a live state. It constructs a common simulation witness for
every pair of next actions. Its `Safe` result quantifies over **any**
assignment of instruction marks.

* `waits` protects the four futex bytes on entry against ordinary writes
  and protects the timeout throughout entry and sleep against ordinary
  reads and writes.
* `writes` makes every ordinary write exclusive against **any** other
  thread's next action, even a failed compare-exchange. The update must
  read any byte it attempts to write.
* `clashes` proves that two ordinary accesses satisfying the production
  `Clash` predicate belong to the same thread.
* `marked_apart` derives the stronger production `StaysApart` predicate
  if each touched byte is ordered or exclusively writable by this thread.
  The first three results do not depend on this marking condition.

The action classifier uses the disjunction from
[NextAccess](../../../../rattle/compiler/backend/aarch64/proofs/apart/specs/Apart.antt).
Intermediate actions are ordinary. On retirement the classifier tests
the permissions recovered from the executing instruction. No caller
chooses those rights. Plain permission and an instruction marked weak
are different properties. The theorem does not assert that every LDR or
STR in the current emitter implements this marking policy.

## From the actual program to the selected marks

[Prepared.prepare](../separation/src/Prepared.antt) constructs the protocol
and sharing laws from the same linked program, source safety and initial
state requirements as the production thread theorem. The caller supplies
neither a sharing invariant nor an ownership map.

[linked_prefix](src/Lib.antt) takes that result and a finite process path.
It proves both the original action safety property and `StaysApart` for the
marks computed by [the selector](../owners/README.md). It covers all
enabled actions. `total` retains each one, even if an operand is absent.
A candidate operand must cover every touched byte. An absent operand,
an absent local or a failed private test selects a strong mark. A mark
alone grants no access. The proof uses the current simulation state to
compute this policy. Applying the stronger conclusion directly to the
emitted marks requires the compiler agreement in `selected_apart`.

## Reproduce

Use the generated AArch64 source mounts from the
[proof view](../../theory/view.sh). Set `APART_MOUNTS` to that view's
`rattle/build/mounts` and `ANTT` to the checker, then run
`python3 -IB check.py` here. The script stages the production Apart
module and the assembler and model dependencies. It leaves the working
tree and generated mounts unchanged. [Recorded check](check.txt) used
the normal cache.
