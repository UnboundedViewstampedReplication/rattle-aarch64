# What differs from x86-64's text

- `lemmas/Running.antt`: the word on the stack at `index` is at `[rsp + 8 * index]` (AArch64's convention: no return address on the
  stack), in `word_is_small`. No other line differs from x86-64's `codegen/common/refinement/lemmas/Running.antt`.
