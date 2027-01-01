# `x86/inst` for AArch64

A scalar float write clears the bits above it (`fadd`, `fcvt`, `scvtf`, `fmadd`). x86-64's keeps the destination's.

| File | Difference |
|---|---|
| `specs/Floats.antt` | `scalar` gives the result with 0 above |
| `specs/Meaning.antt` | the fused step gives the result with 0 above |

An arithmetic operation's NaN is AArch64's (`Rattle.arm64_floats`).
