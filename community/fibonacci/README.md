# Call Rattle from Python on ARM64 Linux

[Simon Massey](https://github.com/parasxos/rattle-arm64/pull/1) wrote this
Fibonacci library and its Python tests. The library exports one C function,
`uint32_t fib(uint32_t n)`. Try the largest result that fits in 32 bits.

From the repository root, use a [built ARM64 Linux compiler](../../ARM64.md#build-the-compiler-and-run-hello),
its matching source, a C compiler and Python 3.10 or later.

```sh
cd community/fibonacci
sh build.sh
python3 driver.py 47
python3 test_fib.py
```

Expect `2971215073` and three passing tests. The tests compare the shared
library with Python for every index from 0 to 47 and repeat calls in one
process. Try `python3 driver.py 48`. The caller rejects it before loading
the library because the next result, 4807526976, exceeds a 32-bit unsigned
integer. Other C callers must enforce the same limit.

To reuse an existing compiler, set `RATTLE_ROOT` to the matching source
directory containing `library/core`. The script uses `$RATTLE_ROOT/build/rattle`
unless you set `RATTLE` to a different executable. It rebuilds core and
the example in a fresh directory, then writes `build/libfib.so`. Use
`python3 driver.py --library /path/to/libfib.so 10` to try another trusted
build, or set `FIB_LIB` to its absolute path for the tests.

## What was checked

The [Preview 3](https://github.com/parasxos/rattle-arm64/releases/tag/v0.1.0-arm64-preview.3)
compiler (`a091973a863e`) passed all 48 inputs on ARM64 Linux.
This example uses the [original C ABI source](https://github.com/parasxos/rattle-arm64/pull/1/commits/db799cfa596c6038888968ac301828b33e56883e)
with a portable build script and a bounded Python caller. It links with
`--unproved`. Simon's [separate contract and proof](https://github.com/parasxos/rattle-arm64/pull/1/commits/c3ca8037c9073c44f5eec579577a3d1b3e2fa44f)
are for a different crate. The shared object has no proof.

## Run the same function on Apple Silicon

This [command line example](src/main.rt) adapts
[Simon Massey's CLI](https://github.com/UnboundedViewstampedReplication/rattle-aarch64/blob/c3ca8037c9073c44f5eec579577a3d1b3e2fa44f/examples/fib/main.rt)
from [PR #1](https://github.com/parasxos/rattle-arm64/pull/1).
It checks the index before calling [the Python example's `fib`](src/lib.rt).

With [rattle-mac](../../macos/package/dev/README.md) installed, run from
the repository root.

```sh
out=$(mktemp -d)
rattle-mac community/fibonacci/fib.crates --unproved -o "$out/fib"
"$out/fib" 46
"$out/fib" 47
"$out/fib" 48
```

Expect `Fibonacci(46) = 1836311903` and `Fibonacci(47) = 2971215073`.
For 48 the program prints the allowed range to standard error and exits
with status 2. This build skips proof checking.
