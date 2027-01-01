# `x86/theory/laws` for AArch64

A scalar float write clears the bits above it (`fadd`, `fcvt`, `scvtf`, `fmadd`). x86-64's keeps the destination's.

| File | Difference |
|---|---|
| `specs/Lemmas/Rows.antt` | the scalar rows fit by truncation |
| `specs/Lemmas/Floats.antt` | an arithmetic operation's NaN is AArch64's |
| `specs/Lemmas/FloatLanes.antt` | the same, lane by lane |
