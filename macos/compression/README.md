# Check zlib streams on Apple Silicon

This check builds [the zlib example](../../rattle/examples/zlib/README.md)
as native Mac programs, and tests that they exchange data with zlib 1.4 at
every level that each supports. It is a finite test. **No proof covers a Mac
executable.**

```sh
curl -LO https://github.com/madler/zlib/releases/download/v1.4/zlib-1.4.tar.gz
python3 -B macos/compression/build.py /path/to/rattle-host "$PWD/zlib-programs"
python3 -B macos/compression/check.py --zlib zlib-1.4.tar.gz \
  --compress zlib-programs/compress --decompress zlib-programs/decompress \
  --reference zlib-programs/reference
```

You need Apple Silicon, Python 3.9 or later, Xcode command line tools, and a
trusted hosted compiler that takes `--target aarch64-macos`, such as
`rattle-host` from the [developer package](../package/dev/README.md).
`--mode` chooses O3 for the whole program, which is the default, the `quick`
generator or the `baseline` one.

[Our results](results.json) are from an Apple M2 Max with macOS 27.3. The programs of all
three modes passed, and each wrote the 143 pinned streams byte for byte.

## What it checks

`check.py` generates nine inputs, from no bytes to a mebibyte, and takes four real
files from the zlib archive, up to 3.8 MB. For each input at levels 0 to 10, it checks that

* `compress` writes the same stream twice, and the one in [streams.json](streams.json)
* zlib 1.4, Python's own zlib, the native `decompress` and the native
  [reference decoder](../../rattle/examples/zlib/reference/src/main.rt) each give the input back
* the header is zlib's for that level, up to level 9, zlib's highest
* both zlib 1.4 and `decompress` refuse seven corrupt forms of the stream, such as a
  wrong checksum, a missing byte and an extra byte.

In the other direction, `decompress` reads zlib 1.4's streams for each input at levels 0 to 9,
and at level 6 with each strategy and window size. It refuses each with a wrong checksum.
It also has to agree with zlib 1.4 on every prefix and every flipped bit of a short stream, and
on 2,000 seeded streams with up to three flipped bits. The reference decoder does so on 20,000.

The archive's SHA-256 is the one in the example's
[benchmark](../../rattle/examples/zlib/benchmark/sources.txt). `check.py` refuses any other,
and builds its own library from it.

## Where the pinned streams come from

Rattle's compressor makes other choices than zlib, so its streams differ from zlib's.
`streams.json` has the lengths and SHA-256 digests of the streams that an independent build gave
on x86-64 Linux. [rust.py](rust.py) leaves the contracts, ghost code and machine code out of the
example's sources, and compiles what remains with rustc and Rust's own library. Neither a Rattle
compiler nor its library takes part. We used rustc 1.100.1. To repeat that on Linux or a Mac, run

```sh
python3 -B macos/compression/rust.py "$PWD/rust-programs"
python3 -B macos/compression/check.py --zlib zlib-1.4.tar.gz \
  --compress rust-programs/compress --decompress rust-programs/decompress \
  --reference rust-programs/reference
```

After a change to the example's compressor, add `--record --streams NEW_FILE` to write new streams.

## Test the check

```sh
RATTLE_ZLIB_ARCHIVE=zlib-1.4.tar.gz python3 -B macos/compression/test_check.py
```

It runs the check on substitute programs, and expects it to find each of seven planted faults.
It needs no Rattle compiler.
