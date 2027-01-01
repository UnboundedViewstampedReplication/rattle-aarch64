# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `lemmas/Builtins/Generic/Bits.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Builtins/Generic/Bits.antt`. <!-- sha256 05f5b7a7a8611399e2f6f7ae4386756b8dd6b3bc37e1fb427d1be74f22732628 -->
- `lemmas/Builtins/Generic/Shapes/Words.antt`: generated: `2 ^ 47` is `2 ^ 48` on 2 lines (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Builtins/Generic/Shapes/Words.antt`. <!-- sha256 04f30de90760df5eb5ab01581c5a6f0f0e2e0c6208ce4682e70a2b5f87cf66dc -->
- `lemmas/Machine/Accesses.antt`: generated: `2 ^ 47` is `2 ^ 48` on 2 lines (an address bound: user space is 48 bits), 2 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/common/rules/lemmas/Machine/Accesses.antt`. <!-- sha256 fcc7b12c1c2aa267e3bea83a4fc42551ecb921f4c0d0442d15d055c962ad3192 -->
- `lemmas/Machine/Storage.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Open/Fusing.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/common/rules/lemmas/Open/Fusing.antt`. <!-- sha256 74d5a90aa8d450c7455ebd46bc3896abee11bdf164b780094ffb0ec86c02bb06 -->
- `lemmas/Open/Laid.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Open/Laid.antt`. <!-- sha256 9e56600ea80f035863391632895146657b4014289aa254360419f2baa947310c -->
- `lemmas/Open/Lending/Borrowing.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Open/Lending/Borrowing.antt`. <!-- sha256 934f6633727a0b924fdb3e529c7c46eea4d451aa9787207a46a5d3babd17f9c6 -->
- `lemmas/Open/Listed.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Open/Storage.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Open/Updating.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Reading/Builtins/Generic/Arguments.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Reading/Builtins/Generic/Arguments.antt`. <!-- sha256 a17d7d9f69a0ef7a07a1f14102aa24aedf7bc039157f071def1177809c91dfa4 -->
- `lemmas/Reading/Builtins/Generic/Cache.antt`: generated: `2 ^ 47` is `2 ^ 48` on 4 lines (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Reading/Builtins/Generic/Cache.antt`. <!-- sha256 ffd12f52048a9c7be1cea4b80e45b7fa7447c6dd9aad3544c41b655a39d0f4c3 -->
- `lemmas/Reading/Builtins/Generic/Descriptors.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Reading/Builtins/Generic/Descriptors.antt`. <!-- sha256 2f998c2b3b633c39928c55587a3fed7f3979ce1173b75d119c55bf341d532ad6 -->
- `lemmas/Reading/Builtins/Generic/Own.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Reading/Builtins/Generic/Own.antt`. <!-- sha256 3cda1e3a7406a458b835016ed3353816f346a714a58f81f21659bc0a2f9b4ddd -->
- `lemmas/Reading/Builtins/Memory.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/common/rules/lemmas/Reading/Builtins/Memory.antt`. <!-- sha256 a45a0cd0dfcb8d149bc1e535a8d0aa507da07d317a84694ad23ac0ffabe416e4 -->
- `lemmas/Scopes/Ceding.antt`: edited in place: `2 ^ 47` is `2 ^ 48` on 0 lines that `addresses.tsv` lists (an address bound). The rest of this file is its own copy. <!-- lines 0 -->
- `lemmas/Wrapper/Buffers.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Wrapper/Buffers.antt`. <!-- sha256 6772454a4dc45238b06c713616565bda256ce191fc0f8810b364fdeb2cc776e1 -->
- `lemmas/Wrapper/Forwarding.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Wrapper/Forwarding.antt`. <!-- sha256 1c70eb48988be7084a88819eaacb3bab83c12120d1d21793000b047c5397a7f5 -->
- `lemmas/Wrapper/Theorem.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits), and no other line differs from x86-64's `codegen/common/rules/lemmas/Wrapper/Theorem.antt`. <!-- sha256 d24b5f0601688ce4a949f3c6a45b97eb500a9312e8e585ae7911608c77f922a2 -->
<!-- addresses.py: end -->

Differences beyond the address bounds above:

- `lemmas/Calls.antt`, `lemmas/Function/Entry.antt`: a stack argument is at `[rsp + 8 * index]` (no return address
  on the stack).
- `lemmas/Calls/Numbers.antt`: the virtual chip has 16 vector registers, so `xmm_number-injective` covers them.
- `lemmas/Calls/Entries.antt`: `IsWellFormed` has `stack_ends`.
- `lemmas/Runtime/Routines.antt`: at a routine's first instruction the caller's stack starts at `rsp`, not
  `rsp + 8` (the statements of `IsEntered.is_below`, `is_under` and the lemmas that show them). `from_state`
  asks that `rsp` is a multiple of 16, which `IsCalled.is_aligned` gives.
- `lemmas/Open/Updating.antt`, `lemmas/Machine/Storage.antt`: the stack's end is bounded by `stack_ends`.

- `lemmas/Builtins/Copying/Calling.antt`: edited: the user space is 2^48 and `readable_is_low` gives the end bound `address + 1 ≤ 2 ^ 48`; a call writes no return address to the stack (no `can_return`, no `is_clear`); the copy, fill and compare routines are native, entered through `runs_copy`, `runs_fill` and `runs_compare` of `x64_refinement`.
- `lemmas/Open/Listed.antt`: `listed_is_read` gives `place + 8 ≤ 2 ^ 48`, not `<`: data may end at 2 ^ 48.
- `lemmas/Scopes/Ceding.antt`: `is_real` gives `address + part.size ≤ 2 ^ 48`, not `<`, for the same reason.
- `lemmas/Open/Storage.antt`: `has_room` takes `is_placed.is_inside` too: the stack's top has no `+ 8` here, so
  `is_above` alone doesn't give that it is above 0.
- `lemmas/Wrapper/Framing.antt`, `lemmas/Wrapper/Terms.antt`: a load's destination is not `rsp`, which the
  virtual chip asks of the lemmas over any register.
- `lemmas/Wrapper/Listing.antt`: a buffer is rounded to 16, so it holds its local's room (`≤`) and is not equal to it.
- lemmas/Wrapper/Saving.antt: `saved_apart`: A64's loads into a register ask that it isn't `rsp`.
- `lemmas/Runtime/Stubs.antt`: a call pushes no return address, so a stub's caller's stack starts at `rsp`, not `rsp + 8`.
- `lemmas/Wrapper/Storage.antt`, `lemmas/Wrapper/Buffers.antt`: what lowers `rsp` rounds to 16, which the virtual chip asks of each write to it; `TakeChain` then checks the stack limit once more.
- `lemmas/Machine/Storage.antt`, `lemmas/Open/Delivering.antt`, `lemmas/Open/Storage.antt`: a frame may end at its
  stack's top (`IsPlaced.is_inside`), so that the stack has an address comes from the limit (`IsCalled.has_limit`).
- `lemmas/Function/Viewing/Entering.antt`: a spot of no bytes at the end of an area lies below the caller's start by
  `IsPlaced.is_below_top`, taken apart from a frame with no area.
