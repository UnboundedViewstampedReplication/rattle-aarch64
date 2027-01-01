# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `lemmas/Building/Bridging.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound, B.4). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Calls/Arriving.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound, B.4). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Calls/Results.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound, B.4). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Moving/Keeping.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound, B.4). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Moving/Tables/Fields.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `codegen/optimizing/lowering/lemmas/Moving/Tables/Fields.antt`. <!-- sha256 e6da300ae7f7a384b3603895459ddc7bc775d04646e2f19be5aa8b57928a7a12 -->
- `lemmas/Statements/Allocating.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound, B.4). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Statements/Shadowing.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound, B.4). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Values/Denoting.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `codegen/optimizing/lowering/lemmas/Values/Denoting.antt`. <!-- sha256 827fbc76503263397d61032f768c3e2497c6e01f9d80184781584533006bc2d8 -->
- `specs/Internal/Moves.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `codegen/optimizing/lowering/specs/Internal/Moves.antt`. <!-- sha256 93fbe9940eabdf5ebeb9896af85901791837be1f0854f7358b75d896407de6f3 -->
- `specs/Internal/Shared/Tables/Places.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `codegen/optimizing/lowering/specs/Internal/Shared/Tables/Places.antt`. <!-- sha256 7404b3fc5f42560bebcaa11bd50b329101d46e5607b8b15cfeef7129aab5d4d3 -->
<!-- addresses.py: end -->

Changed by hand, beyond the address bound:

- `lemmas/Building/Acting.antt`, `lemmas/Building/Bridging.antt`, `lemmas/Moving/Putting.antt`,
  `lemmas/Calls/Arriving.antt`, `lemmas/Calls/Results.antt`, `lemmas/Statements/Allocating.antt`: a frame may end
  at its stack's top here (`IsPlaced.is_inside`), so an address in an area is below 2 ^ 48 by `stack_ends`, and
  the stack has an address by the limit.
- `lemmas/Building/Bridging.antt`: `own_is_writable` gives `address < 2 ^ 48`, as AArch64's `stack_is_mapped` does.
- `lemmas/Statements/Shadowing.antt`: `stack_is_low` is `stack_ends`.
- `lemmas/Open/Frames/Storage.antt`: the stack's top is positive by the limit, with no return address above `rsp`.
- `lemmas/Moving/Keeping.antt`: a large home in the area ends below the callers' part by `IsPlaced.is_below_top`.

Whole words, which the join of the wrapper and the body asks: `IsWrapperOf.is_whole` (`specs/Internal/Shared/Wrapping.antt`), from the assembler's `finish` through `src/shared/wrapper.rt`'s contracts (`Answers/Shared/Wrapper.antt`, `Wrap.antt`), into `Lowers` (`lemmas/Control/Whole/Finishing.antt`, `Joining.antt`).
