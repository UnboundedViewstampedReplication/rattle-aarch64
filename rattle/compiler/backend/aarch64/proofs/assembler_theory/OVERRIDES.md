# What differs from x86-64's text

The lemmas of `x86/assembler/theory` that say nothing about a chip and that `codegen/common` names, over the
virtual instructions. The library has x86-64's name.

- `lemmas/Words.antt`: `load-eq`, `stored-eq` and `sar-eq`, x86-64's text.
- `lemmas/Encodes.antt`: `eqb-refl` and `by_cases`, x86-64's text.
