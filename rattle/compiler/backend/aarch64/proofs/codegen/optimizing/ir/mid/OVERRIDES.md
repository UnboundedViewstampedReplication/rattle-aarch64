# `codegen/optimizing/ir/mid` for AArch64

A scalar float write clears the bits above it (`fadd`, `fcvt`, `scvtf`, `fmadd`). x86-64's keeps the destination's.

| File | Difference |
|---|---|
| `specs/Lanes.antt` | `LaneOp.Lowest` gives the result without the lanes above; only `simplify/cleanup/loose` makes it, where no program sees them |
