# What differs from x86-64's `build`

- `lemmas/Linking.antt`, `lemmas/Pruning.antt`, `lemmas/Chaining.antt`: AArch64's claims are about plain programs
  (`IsPlain`). A claim takes the premise and hands it on; a step that changes the crates takes `KeepsPlain`.
- `lemmas/Stages.antt`: passes compose with `plain`, and `after_guard` takes a guarded pass's result.
- `proofs/Answers/Passes.antt`: the passes' contracts with the guard.
- `proofs/Answers/Steps.antt`: the last step's own look for an uncovered call borrows the crates once more.
- `proofs/Answers/Optimize.antt`: the MIR optimizer's result is guarded once, at the end of its chain.

The crate is proved from the contracts of those below it. One of them, `quick`, has a proof open.
