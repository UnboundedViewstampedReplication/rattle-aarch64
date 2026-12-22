# What differs from x86-64's text

The files of this package that stand beside x86-64's `abi/tables/recipes`, at the same relative paths. `recipes`
reads them in place of x86-64's under `--define=a64_logic=on` (`proofs/recipes_specs`).

- `lemmas/Loaded.antt`: a whole copy for the virtual assembler. A veneer changes a branch's target and not its field, so
  the virtual assembler's specs have no `routed` or `through`.
