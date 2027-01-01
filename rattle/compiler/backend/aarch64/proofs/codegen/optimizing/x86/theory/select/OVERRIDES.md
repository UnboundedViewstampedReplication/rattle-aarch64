# `codegen/optimizing/x86/theory/select` for AArch64

A scalar float write clears the bits above it (`fadd`, `fcvt`, `scvtf`, `fmadd`). x86-64's keeps the destination's.

| File | Difference |
|---|---|
| `specs/Lemmas/Rules/FloatKit.antt` | what a scalar instruction writes is the result alone |
| `specs/Lemmas/Rules/Floats/Operations.antt` | the same for the rules' proofs; `Float-lowest` leaves no lanes above |
| `specs/Choices.antt` | the choices are `arm64_floats`' |
| `specs/Lemmas/Choices.antt` | the processor's NaNs are those choices |
| `specs/Lemmas/Rules/Lanes.antt` | unfolds x86-64's lane results, which AArch64's rest on |
