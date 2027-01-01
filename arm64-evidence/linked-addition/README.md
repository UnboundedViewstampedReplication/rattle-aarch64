# The linked words of one function

`add.rt` adds two numbers that its contract bounds below 256. This takes the words of `add`, 19 instructions and a zero word after them that is never reached, out of the
program that was linked and signed for the Mac, and proves a statement about those words over the A64 model
of this tree ([proofs/Theorem.antt](proofs/Theorem.antt), `linked_addition`).

Run from the first word, with both arguments below 256, an aligned `sp` below 2^63 and the stack limit in
`x27` at least 112 bytes under it, the words reach the return and

- `x9` is the sum (Rattle's own convention returns it there);
- `sp`, `x18` to `x30` and the vector registers are as on entry, and `pc` is `x30`;
- no byte at or above the entry `sp` has changed;
- no step leaves the listed words, faults, or reaches memory more than 112 bytes below the entry `sp`
  ([specs/Bound.antt](specs/Bound.antt)).

## Check it

```sh
KIT=/path/to/kit python3 -B arm64-evidence/linked-addition/check.py
```

It compiles `add.rt` with its proof check, links and signs it with `rattle-native` built from this tree's
[macos/native](../../macos/native), finds `add` by its symbol, reads its words
from the signed file, and requires that a call of the program goes to them. The kit's checker then checks the
theorem on those words. It must refuse the same proof with one word changed (`adds x9, x9, x16` made to write
`x8`), and with a bound of 96 bytes. Last, the program runs all 65,536 pairs and must count no wrong sum.

## Where the words come from

The MIR is what the proof verdict of the kit's compiler writes for `add.rt`. The baseline backend compiles
it and this tree's `rattle-native` links it. Measured on macOS 27.3, M2 Max, with a kit built from commit
`7114c55084afe0d55b4663c2658c347ab14217e5`, whose `rattle-host` has SHA-256
`0a416750014e169ecde5270f6138c363ff739d710b13c27dc1f6beba2c0e5236`.

## Limits

- The theorem is about these words from their first one to the return. It says nothing about the callers, the
  rest of the program, the loader, or other threads.
- The A64 model is trusted to be how the processor runs these words.
- That the words read are the ones the Mac runs rests on the script and on the signature, not on the theorem.
- The 65,536 runs are a test, not part of the proof.
- The changed inputs show that the proof depends on them, not that every change is refused.
