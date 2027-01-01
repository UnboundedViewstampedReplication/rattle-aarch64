# C signatures from a seed, called both ways

`gen.py` writes, from a seed, a Rattle program and a C file with the same 120 signatures: up to 16
parameters of integers of 8 to 128 bits, `f32`, `f64`, `bool` and `repr(C)` structs with arrays and
structs inside, and results of the same kinds, a third of them called through pointers. Four Rattle
threads call every C function, then four threads of C's own call every Rattle export. Each result is
compared with one that C computes from the same seed without a call.

```sh
python3 -B linux-arm64/c-signatures/check.py --rattle PATH   # baseline and -O3
```

The control exchanges two parameters on C's side, and both directions have to report it.

In Rattle `n as T` needs that the number fits in `T`, and an `--unproved` build doesn't check it, so
a negative `i8 as u64` or 300 `as u8` may give anything. The generator therefore masks before a
narrowing cast and reinterprets with `cast_signed` and `cast_unsigned` where a value changes sign.

Limits: slices, enums, pointers into data, variadic functions and more than one level of callbacks
aren't generated. The build is `--unproved`, and no theorem covers a program with C code.

On an ARM Linux machine of GitHub, seeds 1 to 3 at the baseline and `-O3` gave 240,000 calls in each
direction each, none wrong, and both controls were refused
([run 52349776217](https://github.com/parasxos/rattle-arm64/actions/runs/52349776217)).
