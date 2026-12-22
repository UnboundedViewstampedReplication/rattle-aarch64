# What differs from x86-64's text

The files of this package that are real files beside the x86-64 crate's, with the same relative paths. Each is a whole-file copy with only the named lines edited.

<!-- addresses.py: begin -->
- `src/Proofs/Frame.antt`: generated: `2 ^ 47` is `2 ^ 48` on 1 line (an address bound: user space is 48 bits, B.4), and no other line differs from x86-64's `refinement/function/src/Proofs/Frame.antt`. <!-- sha256 4389220c606cafea2c0fb55f729770cfb30f14d2c6248c2600fc6b30ac57a400 -->
<!-- addresses.py: end -->

By hand: no guard page. `src/Agreement.antt` asks of a mapped address only that it is below 2^48, and has the field
`stack_ends`: the stack ends below 2^48, which the page used to give. `src/Proofs/Moves.antt` takes the bound from it.
