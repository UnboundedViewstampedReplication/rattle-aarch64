# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `specs/Frame.antt`: generated: `2 ^ 47` is `2 ^ 48` on 3 lines (an address bound: user space is 48 bits), 2 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/common/interface/specs/Frame.antt`. <!-- sha256 c864b44e13e8f9d9a8fc668546c0a4275caad16c7105fc8ea87ede87c1b87462 -->
<!-- addresses.py: end -->

- `specs/Compiled.antt`: the record `X86` has the chip and `Follows chip` in the place of `machine` and
  `is_version_3` (no `IsVersion3`); the copy, fill and compare routines are native fragments
  (`HasNativeFragment`); it takes `entry_is_aligned` (a routine's address is a multiple of 4), which
  `theory/final` proves of a loaded program. `IsRight` and `IsCompiled` are x86-64's text.

The call convention is AArch64's (`aarch64/baseline/refinement/specs/Convention.antt`): the return address is in the
link register, not on the stack.

- `specs/Names.antt`: the word on the stack at `index` is at `[rsp + 8 * index]`, not `[rsp + 8 + 8 * index]`.
- `specs/Boundary.antt`: `return_address` is `core.link`; at a function's first instruction `rsp % 16` is 0 and
  `r15 ≤ rsp`; a return leaves `rsp` as it was (the field keeps its name, `has_popped`); `callee_top` has no
  word for a return address.
- `specs/Frame.antt`: `top` has no word for a return address (beside the address bounds above). So `IsPlaced.is_inside`
  asks `base + area ≤ top`, not `<`: a function with no frame and no parameters on the stack has `base = top`.
  `IsPlaced.is_below_top` keeps `<` for a frame with an area, which x30 lies above.
  `IsPlaced.is_above_start` is new: the base is above the stack's first byte.
- `specs/Boundary.antt` also: `IsCalled.can_return` is `IsCodeAddress` (a multiple of 4), as the baseline's
  `IsStart` asks, not `IsUserAddress`. It adds `same_return`, `same_stack_word` and `called_of_start`, which tie
  this convention to the baseline's, since code of one generator calls code of the other.
- `specs/Boundary.antt`: `CanAccess.is_low` is `address + size ≤ 2 ^ 48`, not `IsUserAddress (address + size)`: the
  last byte of the address space may be data, as for the baseline (`lemmas/Copies.antt`, `IsLow`).
- `specs/Boundary.antt` also: `IsReadyFor` asks `IsCodeAddress` of the code that an indirect call goes to, a C
  pointer's address or the word below a descriptor, not `IsUserAddress`. x86-64's `call` takes any address;
  `blr` and `br` fault on one that isn't a multiple of 4. Lowering shows it from where function pointers come
  from: they are routines' entries, and `Host.entry_is_aligned` (`baseline/refinement/specs/Host.antt`) says
  that each entry is a multiple of 4, as for the baseline's indirect calls (`rules/lemmas/Calls/Entries.antt`).

- `specs/Compiled.antt`: `IsJoinOf` asks that the first part be whole words.
