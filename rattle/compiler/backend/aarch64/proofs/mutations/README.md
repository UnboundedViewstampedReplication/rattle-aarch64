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

## Reusing a refusal

[reuse.py](reuse.py) runs the same false versions and keeps one record for each. A record is used
again only while the change, the refusal expected of it ([expected.tsv](expected.tsv)), the code
that judges a message, the files that its proof target can reach, the code that copies them, the tools, the environment and
the runner image are all as they were. A proof runs in a copy of the tree that holds those files
alone. How long a run took and how the rows are split into jobs are not in the key. A record that is missing, older than 30 days, or from a run that failed or did not refuse as
expected is not used. Of the records used, about one in twenty and at least one per generator are run
again, chosen by the run's id: if the message, the claim or the place differs, the command fails and
that record is barred. It reports the ids, the runs they come from, their ages and totals.

    python3 rattle/compiler/backend/aarch64/proofs/mutations/reuse.py

A small list: add `--only baseline-operation O3-operation`. What makes a record stale is tested
without a proof, in seconds, by `python3 test_reuse.py` in this folder.

Limits:

- The files are those of a whole proof target and of the packages that loading it takes, so a change
  of one of them makes every row of that target stale, also when the changed function does not use it.
- Where the expected text is a tactic's own failure, such as `grind` found no proof, it does not name
  the function: the unchanged target passing is what ties it to the change.
- A repository rule reads folders that no query names: `TREES` in reuse.py lists them by hand. A rule
  that starts to read another one fails the control until the folder is listed.
- Repositories that Bazel fetches are covered by the module lock and Cargo.lock, not read again.
- Without `RUNNER_IMAGE` in the environment, the image is told by /etc/os-release and the list of
  installed packages.
- A record is a plain file that whoever can write the store can forge. The sample would find that
  only for the rows it takes.
