# What differs from x86-64's assemble theory

This is not a twin file by file: x86-64's says which bytes of a list each item is (`Assembled`, over `image_theory`).

- `specs/Assembled.antt`: says which fragment of the virtual assembler each item is, not which bytes, because emit's
  theorem on AArch64 takes `Meets code ..` and `finish` gives that from fragments. No `Spelled`, `Sound` or `Piece`.
