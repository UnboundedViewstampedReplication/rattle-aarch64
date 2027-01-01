# `codegen/optimizing/theory/lanes` for AArch64

A scalar float write clears the bits above it (`fadd`, `fcvt`, `scvtf`, `fmadd`). x86-64's keeps the destination's.

| File | Difference |
|---|---|
| `specs/Lemmas/Lowest.antt` | `lowest_word` states the result without the lanes above |
