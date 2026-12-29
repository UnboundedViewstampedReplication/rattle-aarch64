# Every range of a linked Linux program

```sh
python3 -B arm64-evidence/linked/check.py KIT CONTAINER THERE --record arm64-evidence/linked/ranges.tsv --controls
```

KIT is an installed Mac package with the hosted compiler, CONTAINER a running ARM64 Linux container, THERE a
new folder in it. The check links [app.rt](app.rt) for ARM64 Linux
at baseline and strict O3 and splits all of the code into ranges: each function, and each gap between
functions. The ranges have to add up to the size of the code. Each of the two linked files also runs in
the container and has to print `total: 83` and end with status 83. [ranges.tsv](ranges.tsv) lists every
range, and above them each run with the file's SHA-256.

Exit status 0 says that the list is complete, that no range is refused (MIR and words differ) and that
both files ran. It doesn't say that a file is checked.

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

## What a changed bit does

```sh
python3 -B arm64-evidence/linked/mutate.py KIT CONTAINER THERE --record arm64-evidence/linked/accepted.tsv
```

CONTAINER is a running ARM64 Linux container with gcc, THERE a new folder in it. [mutate.py](mutate.py)
takes every single-bit change of every word of the 29 checked ranges (`--sample N --seed S` picks N),
each in a private copy, and asks the check again. An accepted change that no rule explains is run by
[run.c](run.c), which calls the function as it is and as changed with the same 2000 sets of arguments.

With kit 0.3.2, of 33824 changes:

| | changes |
|---|---|
| rejected: other paths, or a rule of the code broken | 15466 |
| unknown: the check can't read the changed code | 15406 |
| equivalent: no path reads the word, or it only moves the assumed stack check | 1204 |
| accepted, no rule explains it, same answers on every run | 1483 |
| accepted, no rule explains it, not run | 265 |
| accepted, and the function answers otherwise | 0 |

The 1748 accepted ones without a rule are not shown to be harmless: the runs look at the answer and the
saved registers, not at memory, and only at some arguments. [accepted.tsv](accepted.tsv) lists every one.

The first runs found 328 changes that the check accepted and that changed what the function does. All
came from three gaps in how [../validate](../validate/README.md) reads words, which are closed:

| smallest case | change | what it showed |
|---|---|---|
| `alloc::vec::buffer::least_capacity`+32, `0xf81e83a9` | bit 21: a store becomes another instruction | arguments 0 0: 1, not 4 |
| the same function +52, `0x53001d29` | bit 22 or 31: no bit field instruction | illegal instruction |
| `app::add`+24, `0x9100013f` | bits 10 to 13: the stack pointer not a multiple of 16 | bus error |

Before the runs, run.c has to answer `same` for `app::mix` as it is and otherwise with its exclusive or
made an or.
