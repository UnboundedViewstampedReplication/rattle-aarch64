# The lowering, instruction by instruction, on Apple silicon

Each case is a few x86-64 instructions, made into AArch64's by one of the two libraries that do that,
run on an Apple M2 Max (macOS 27.3) with seeded values, and compared with a reference for x86-64:
every register, the flags through the instructions that test them, and each byte of memory that the
reference wrote or might have.

    python3 -B rattle/compiler/backend/aarch64/lower/tests/mac.py --kit KIT --out forms.tsv

`KIT` is a Mac release of the compiler. The run takes about three minutes.

| | Forms run | Cases | Vectors | Cases refused | Vectors differing |
| --- | ---: | ---: | ---: | ---: | ---: |
| `x64_lower` (O3 and Quick), seed 11 | 181 | 10,509 | 133,172 | 876 | 0 |
| The emit layer (baseline), seed 7 | 80 | 2,836 | 68,617 | 0 | 0 |

A second run with seed 20261228 for both gave the same counts, with nothing differing.
[forms.tsv](forms.tsv) has the counts for each form.

**A condition after two ways.** 420 of the cases take one of two paths, each of which sets the flags
with other instructions or widths, and read a condition after the paths meet. 396 run clean over
18,612 vectors and 24 are refused (a carry after an addition on one path). Then one condition is turned
in the built code of each of the 396: all 396 differ from the reference.

A refused case is one that the library declines to lower, so the function is compiled by the baseline
instead. The causes: a carry that AArch64 doesn't have at that place, flags that nothing left, a test
of parity, a division of 128 bits, a lane operation with no instruction, and a register that doesn't
exist. Since the flag rules were changed for the proofs, a test after `lzcnt` or `tzcnt` is one of them.

**Forms with no case**, so nothing here says what they do:

- `x64_lower`: 13, the operations on 256 bits (`Long`), jumps, calls, returns, the stack, `Sync` and
  `Pause`.
- The emit layer: 91 of its instructions, mostly those that were added for native code generation
  (vectors, memory operands, pairs). Its cases run a Python copy of the lowering of its other 80 forms;
  `virtual/check.sh` compares that copy with what the proofs say of the lowering, and was not run here.

This compares with a model of x86-64 written for these tests, not with an Intel processor. The floats
that an operation makes may have any NaN's bits.
