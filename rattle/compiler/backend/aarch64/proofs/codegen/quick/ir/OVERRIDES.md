# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `specs/Program.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), 1 of them with more than the number (the fourth column of `addresses.tsv`), and no other line differs from x86-64's `codegen/quick/ir/specs/Program.antt`. <!-- sha256 7640bc740d6af7c89dd35555251682469fc6de5cba554c7c0c4d6d0be9952157 -->
<!-- addresses.py: end -->

- `specs/Operators.antt`: what the processor chooses (`x86_floats`, the name kept) is `arm64_floats`' NaNs.

## What the lines change

- `specs/Program.antt`: the hidden shadow of a base is that of `min slot (2 ^ 48 - 1 - window)`, the window being the slots that hidden objects may take (`area`,
  and one more for a function that makes no call), which is the slot
  itself for every frame on a stack, and wraps for none. The slot is the base, but for a function that makes no call
  and has no area, whose slot is one below: its base may be the top of its stack.
