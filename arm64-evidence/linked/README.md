# Every range of a linked Linux program

```sh
python3 -B arm64-evidence/linked/check.py KIT --record arm64-evidence/linked/ranges.tsv --controls
```

KIT is an installed Mac package with the hosted compiler. The check links [app.rt](app.rt) for ARM64 Linux
at baseline and strict O3 and splits all of the code into ranges: each function, and each gap between
functions. The ranges have to add up to the size of the code. [ranges.tsv](ranges.tsv) lists every one.

`checked` means what it means in [../validate](../validate/README.md): every path of the function's MIR
and of its words in the linked file has the same branch conditions, calls and result. A call that the
words don't make is run in place in the MIR. It is a checking tool, not a proof.

With kit 0.3.2:

| | baseline: ranges, bytes | O3: ranges, bytes |
|---|---|---|
| application, checked | 5, 532 | 0 |
| application, not supported | 1, 552 | 1, 128 |
| library, checked | 24, 3696 | 0 |
| library, not supported | 623, 161508 | 36, 25320 |
| runtime, no MIR | 139, 37532 | 139, 37532 |
| padding (zeros or no-ops) | 214, 1760 | 133, 1164 |
| bytes with no name | 532, 22420 | 10, 2304 |
| all code | 228000 | 66448 |

So most of the code is not checked. The application's range that isn't is `main`, which formats and prints;
at O3 everything else is inlined into it. Most library functions use pointers, generic types or memory,
which ../validate doesn't model. The bytes with no name lie between functions in the code section; the
check doesn't read them, though they look like tables.

The controls change one word of a checked function, drop a function's name and leave a range out. The
changed function is no longer checked, the dropped one is listed as bytes with no name, and the sum is
refused.
