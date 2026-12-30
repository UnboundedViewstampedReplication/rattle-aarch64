# `fmla` is four scalar `fmadd`s, on the chip

The model gives `fmla` by vector, on `4s` and `2d`, the scalar fused multiply-add in each lane.
[fma.c](fma.c) asks a processor whether it does the same: it runs `fmla` and one `fmadd` for each
lane on the same numbers, with FPCR 0, and compares the result bits and the cumulative flags of FPSR.

```sh
cc -O2 -Wall arm64-evidence/fmla/fma.c -o fma
./fma 1 400000000           # about 20 seconds
./fma 1 1000000 plant       # swaps the addend and a factor on the scalar side: has to differ
```

On an Apple M2 Max with macOS 27.3, on 30 December 2026, `./fma 1 400000000` found no difference for
either form: every triple of 28 special values (zeros, ones, infinities, subnormals, quiet and
signalling NaNs) and 400,000,000 random triples each. The planted run differed in 271,966 of its
vectors on `4s` and 507,297 on `2d`.

This tests one processor. It proves nothing. The [hardware vectors](../../rattle/compiler/backend/aarch64/model/tests/vectors/README.md)
check the model itself against the processor.
