# Why a false version is refused

A changed program or model that its proof refuses shows little until one knows why it was refused.
[mutate.py](mutate.py) puts one false version of each kind (an operation, an operand, an order, an
assumption) into the baseline assembler, the Quick encoder and the O3 relocator, runs the proof and
sorts the checker's message. [recorded.tsv](recorded.tsv) holds the false versions that earlier runs
recorded, with their messages. The one command, at the root of a checkout on ARM64 Linux:

    python3 rattle/compiler/backend/aarch64/proofs/mutations/mutate.py

It first runs the unchanged targets, which have to pass. It fails if a text to replace is not there
exactly once or if a changed proof passes. It restores every file it changes.

The classes, from the message alone: **claim**, a statement that the proof is about is refused (in
a generator, a postcondition of the changed function; in an evidence folder, a theorem that its
README lists); **premise**, only something that the claim stands on is refused; **unrelated**, the
refusal is not the checker's; **unclassified**, a tactic failed without naming a goal, or no message
was kept. Unclassified is not a pass: such a refusal may well be at the claim.

Limits:

- A test, not a proof: one change in a cell shows that this change is refused, not that every
  change of its kind is.
- The baseline row covers the assembler that the baseline generator uses, not the generator's
  theorem. The Quick and O3 rows cover the encoder and the relocator, not the theorems about whole
  functions.
- Rows of recorded.tsv are not run again. They name a change in the words of its record, without
  a line.
- The Darwin model has no false version of an order here: its checks need a model from another
  repository, which this command does not fetch.
- Dropping the bound `pool_start < 2 ^ 30` from the relocator's loop invariant is not refused, so
  it is not one of the false versions.
