# What differs from `passes/quick-specialize/executable`

- `lemmas/{Linking,Theorem}.antt`: hand on that the program is plain.
- `specs/Driver.antt`: `AreBuiltFast` carries that the specialized program is plain where the source is.
- `lemmas/Items/Theorem.antt`: derives that from what the specializer says of a version compiled directly, and from
  the link's check of one written as MIR.
- `specs/Driver.antt`, `lemmas/Items/Holding.antt`: name `HoldsProgram` where AArch64 has it.
- `lemmas/Objects.antt`: not on x86-64. It reads the objects against the program and says which altered ones break the claim.
- `specs/Lemmas.antt`: names `Objects`.
