# Connecting the selector to the virtual AArch64 lowerer

[Lib.antt](src/Lib.antt) imports the production
[lowering specification](../../../../rattle/compiler/backend/aarch64/virtual/specs/Lowering.antt),
[encoder](../../../../rattle/compiler/backend/aarch64/assembler/specs/Encoding.antt)
and [ownership selector](../selector). No lowerer is replaced.

* `recovered` starts with any successful selection and one public byte.
  It derives public ownership of every byte, stack validity, alignment and
  range containment. Conversely, `inferred` proves those facts force the
  selector to accept and choose ordered access.
* `connected` uses that range to prove the selector's output is precisely
  the one instruction produced by `lower_spec` for the corresponding
  virtual LoadAcquire or StoreRelease. It proves `is_lowered` and equality
  of all four encoded bytes to the width and register formula in `encoding`.
  This holds at all four widths with any virtual base, including RSP,
  and any virtual data register except RSP. The offset is zero.
* `fence` proves virtual Fence lowers to a single DMB ISH, word
  `0xd5033bbf`. The two 64-bit RDI/RSI examples give `0xc8dffc01` and
  `0xc89ffc01`.

The production compiler still needs to supply a correct byte ownership map
for the epoch, use the inferred classification when choosing virtual input,
and place fences where required. This theorem checks the production
specification and its encoder. It does not show that the running compiler
uses this selector, prove source escape analysis, or cover address formation
with nonzero displacements.

## Scoped reproduction

Use an AArch64 Linux checkout with the usual `rattle/build/mounts-proofs`
already generated and `antt` on PATH. From the repository root run

```sh
python3 -B arm64-evidence/ow/ordering/lowering/check.py
```

The runner uses the repository's virtual type generator and mounts the
three unmodified virtual spec files needed for this proof in a temporary
project. This avoids the default x86 assembler mount. The single-file
[check](check.txt) uses the regular AnTT cache. It accepted 17 declarations
with zero holes, trusting 67 cached modules and 15 local declaration groups.
