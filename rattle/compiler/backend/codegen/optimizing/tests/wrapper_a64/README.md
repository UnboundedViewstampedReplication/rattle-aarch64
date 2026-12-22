# The AArch64 wrapper, run

A generic function's code at O3 starts with a wrapper, which sets aside what only its table can measure and then calls the body (`lowering/src/shared/wrapper.rt` for x86-64, `wrapper_a64.rt` for AArch64). Nothing reaches the AArch64 wrapper from a build yet, since AArch64 builds no code at O3. So this test lowers generic functions, and runs the wrapper that each gets, on AArch64.

| File | What it does |
|---|---|
| `src/main.rt` | `wrapper_a64_code` lowers six functions with `to_mid::lower`, and prints each wrapper's bytes and relocations, with what its list should hold |
| `run.c` | `wrapper_a64_run` reads them, and runs each many times, with a table of fake types, a body that records what it is given, and stubs for `Routine::Start` and the overflow |
| `test.sh` | Pipes the first into the second |

The cases:

| Case | What it sets aside |
|---|---|
| `buffers` | A buffer for a local of the parameter's type, that a swap needs |
| `steps` | A buffer of a term made from the parameter, and eight saved registers, floats among them |
| `storage` | One storage of the parameter's type |
| `nested` | Storage of a term, inside storage of the parameter's type |
| `on the stack` | A buffer, and three words that come on the stack |
| `both` | Buffers, and the nested storage |

Each case runs with the table ready, and with the table's first slot empty, so that the wrapper starts it. `run.c` repeats the x86-64 wrapper's arithmetic from `wrapper.rt`, and checks:

- the body is called once, with its arguments, `x7` and the floats as they were, and `x6` at `x29`;
- the frame record, the list's size, the table, each buffer and where the storage ends, as the list has them;
- `sp` at the call is the x86-64 wrapper's, rounded down to 16, and the stack words are where they were;
- `x19`, `x20`, `x21`, `x27`, `x28`, `x29` and `sp` are what they were after the return;
- each number that the wrapper compares with the limit (`x27`) overflows when the limit is one above it, and none does when the limit is the lowest of them.

By hand, on AArch64 with the compiler's crates built, `./wrapper_a64_code | ./wrapper_a64_run` says `all checks passed`.

What no case runs: a chain with a type that has no layout (its info is zero), a list of more than 256 bytes, which takes about 29 buffers, and a slot that is more than 255 bytes from its table. The code for those is the same step with a far offset, and it is read and not run.
