# What differs from x86-64's layout theory

A file here replaces the file of `codegen/optimizing/x86/theory/layout` at the same path. All others are x86-64's.
On AArch64 `Enter` makes the frame, `sp` stays where it is until `Leave`, the return address is in `x30`, and there
are no upper halves of vector registers to clear.

- `specs/Laid.antt`: no `Begins`, `Bumps`, `Clears` and no lowered frame. `Opens` is `Enter` at item 0 or no code,
  `Frees` is `Leave` or no code. A function that calls has to keep `x30` (`Sends.linked`), and calls align by `size`.
- `specs/Agrees.antt`: `Layout` has `size` (what `Enter` lowers `sp` by) and `link` for `lowered`. The incoming words
  are at `size`. `Continues.back` holds where the frame keeps the return address: a frameless leaf has no such word,
  and the one at `sp` is its caller's, which the area may hold.
- `specs/Running.antt`: `Freed`, `Unmakes`, `Hands` and `Entered` speak of `Enter` and `Leave`. `RspMoved`, `Cleared`,
  `RspBack` and `RspLowered` are gone. The new items name no label and no place.
- `lemmas/Agreeing.antt`: the incoming words are at `size`. `size_top` and `link_size` say what `Apart.size` gives.
- `lemmas/Reading.antt`, `lemmas/Writing.antt`, `lemmas/Moving/Words.antt`, `lemmas/Moving.antt`: the bounds of the
  frame and the offsets of the incoming words are by `size`.
- `lemmas/Writing.antt`, `lemmas/Moving/{Words,Vectors}.antt`, `lemmas/Coded.antt`,
  `lemmas/Tables.antt`: `back` takes the premise that the frame keeps the return address.
- `lemmas/Building/Homes.antt`: cases for `Enter`, `Leave` and `StoreRelease`.
- `lemmas/Building/Growing.antt`: `freed_grew` and `freed_plain` for `moved_grew` and `cleared_plain`; cases for the new
  items; `Hands-plain` and `Unmakes-plain` over `Freed`.
- `lemmas/Building/Lines.antt`: a call clears nothing first, so no `Clears-of` and one push fewer in `does_call`.
- `lemmas/Building/Ends.antt`: one way to return and one to jump to a callee, over `Freed`; x86-64's cases by
  `lowered` and by how `rsp` moves are gone.
- `lemmas/Finishing.antt`: the opening code is `Entered-bare` or `Entered-framed`; cases for the new items.

`proofs/Lib.antt`, `specs/{Frames,Lib,Lemmas}.antt` and `src/lib.rt` are x86-64's.
