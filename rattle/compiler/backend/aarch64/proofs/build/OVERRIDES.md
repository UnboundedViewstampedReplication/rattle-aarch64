# What differs from x86-64's `build`

- `lemmas/Linking.antt`, `lemmas/Pruning.antt`, `lemmas/Chaining.antt`: AArch64's claims are about plain programs
  (`IsPlain`). A claim takes the premise and hands it on; a step that changes the crates takes `KeepsPlain`.
- `lemmas/Stages.antt`: passes compose with `plain`, and `after_guard` takes a guarded pass's result.
- `lemmas/Copies.antt`: also hands on that the new program stands for the old one (`stands_for_original`).
- `proofs/Answers/Passes.antt`: the passes' contracts with the guard.
- `proofs/Answers/Steps.antt`: the last step's own look for an uncovered call borrows the crates once more.
- `proofs/Answers/Optimize.antt`: the MIR optimizer's result is guarded once, at the end of its chain.
- `proofs/Answers/Steps.antt`, `proofs/Invariants.antt` and `proofs/Invariants/Loop.antt`: a successful build with
  the baseline or the optimizing generator, after retries too, ensures `HasForm` (`aarch64/build/specs/Internal.antt`):
  the program that the generator was given, that code for it is code for the program, its compiled form with
  whatever copies it made, that this program stands for the one that the MIR optimizer was given, and, if the
  build made no copies, its compiled form without them. A build with no optimizer, as `--baseline`'s, also ensures
  that it made none. `aarch64/build/src/config.rt`, `optimize.rt` and `generate.rt` are AArch64's own files for it,
  each with a `.diff` from x86-64's that `aarch64:twins_test` checks.

The crate is proved from the contracts of those below it. Those of `quick` are proved in `proofs/flat` (`flat:flat_test`).
