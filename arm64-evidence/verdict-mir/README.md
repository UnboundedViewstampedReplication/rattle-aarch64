# The verdict's MIR on a Mac, ARM64 Linux and x86-64 Linux

The verdict writes the MIR that it verified (`verdict --mir`), and the code generator is given nothing else. For
five programs of `rattle/tests` (`programs/hello`, `programs/cat`, `programs/quadratic/solve`, `programs/keyed/bank`
and `dialect/closure_bounds`) the three hosts write **the same bytes** (`results.tsv`). So there is no
target-specific metadata in these files, no semantic change and nothing unexplained.

All three compilers are of revision `7114c55084af` of this port, with its library and logic: on the Mac
(macOS 27.3, M2 Max) a kit built from it, on both Linux hosts the compilers that the `build` and `intel-build` jobs
of the workflow built. The x86-64 host is this port's source built for x86-64, not upstream's own release. A later
compiler on the Mac, of revision `69b40a14a`, wrote the same five files.

Control: with one byte of `hello`'s text changed, `compare` fails and names `hello`; the two files differ in one
declaration, `hello::main::string-0`.

This compares five programs. It is no proof that the MIR of any program is independent of the host.

## The commands

`gh workflow run linux-arm64.yml -f jobs=mir` writes `mir-arm64` and `mir-x86-64`. On a Mac with a kit `KIT` of
the same revision, whose checkout is `SOURCE`:

```sh
python3 arm64-evidence/verdict-mir/mir.py run SOURCE KIT/bin/rattle-host KIT/share/rattle/logic mac
python3 arm64-evidence/verdict-mir/mir.py compare mac=mac arm64-linux=mir-arm64 x86-64-linux=mir-x86-64
node arm64-evidence/verdict-mir/items.mjs mac/hello.mir mir-x86-64/hello.mir
```

`items.mjs` compares two files item by item, to see what differs when the bytes do.
