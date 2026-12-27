# Guarded compare exchange in the production ISA model

[The checked module](src/Lib.antt) executes instruction lists using the
backend's [A64.Step.exec](../../../../../rattle/compiler/backend/aarch64/model/a64/src/Step.antt).
For the [guarded sequence](../../../ordering/fragment/src/Lower.antt),
`guarded` proves equality to one ordinary CASAL up to an extra four
bytes of program counter advance on completion. The equality covers the
entire state, including integer registers, memory, flags and stack pointer.
Both alignment faults are preserved. The proof splits the conditional
store on hit and miss and includes register 31. `operands` proves
preservation of the target address and both source values, and equality
of the model's memory access classifications.

* `direct` specializes the result to X9, the expected operand used by
  [sync.rt](../../../../../rattle/compiler/backend/aarch64/lower/src/sync.rt#L85-L89).
* `with_guard` supplies an alternative instruction list for the
  [virtual lowering](../../../../../rattle/compiler/backend/aarch64/virtual/specs/Lowering.antt#L1104-L1126).
  `virtual_cas` compares that list to the actual `lower_spec` for every
  virtual width, address and value register. The address prefix and
  extension into X16 are shared. The guard reads X16, then CASAL runs.
  The proof carries the equality through the extension into X17,
  flag-setting subtraction and final move into X9.

The theorem treats the list as a straight-line block. It uses the two
CBZ outcomes both reaching the adjacent CASAL. It leaves instruction
fetch, relocation, concrete encoding and interleaving with other threads
outside its scope. The access classifier is conservative on a missed
comparison. This result alone gives no weak-memory ordering guarantee.
Neither production emitter selects this alternative. Adding a word would
change exact code and layout statements, which remain untouched.

From a disposable Linux checkout with AnTT on PATH, run

```sh
(cd rattle && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
python3 -B arm64-evidence/ow/services/proof/cas/check.py
```

[The receipt](checked.txt) records a cache-enabled check. The first
19 declaration groups were reused on the final invocation and the
last group was checked against the generated virtual specification.
