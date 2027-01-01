# What differs from x86-64's text

- `lemmas/Running.antt`: the word on the stack at `index` is at `[rsp + 8 * index]` (AArch64's convention: no return address on the
  stack), in `word_is_small`. No other line differs from x86-64's `codegen/common/refinement/lemmas/Running.antt`.
- `lemmas/Running.antt`: `area_is_fresh` takes its address bounds from the stack's two ends, since a frame may end at
  the stack's end (`IsPlaced.is_inside`).

- `lemmas/Theorem.antt`: `halves_are_right` takes that the wrapper is whole words, and `o3_is_correct` has it from `Lowers`.
