# What differs from `build/theory/tests`

The statements are the same. AArch64's theorem speaks of plain programs only, so:

- `lemmas/Plain.antt` is added: each sample program that the theorems are asked about is plain.
- `lemmas/{Inlined,Pruned}.antt` hand those proofs to the passes' theorems and to the build's claims.
- `specs/Lemmas.antt` lists the added module.
