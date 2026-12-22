# The small machine against the processor

`run.sh` runs the small machine (`../../src`) on the hardware vectors that are recorded by (`../../../../model/tests/vectors`), and checks that it does what the processor did. Nothing here is proved: it is a test, and AnTT refuses the claims that are false.

On AArch64 Linux, with `antt` on the path or in `ANTT`:

    ./run.sh                              all six classes, about 2,000 vectors each, about 6 minutes
    ./run.sh --classes float --count 300  a short run
    WORK=DIR ./run.sh --no-record         with the recording of an earlier run in DIR

## What it checks

For each vector that the processor ran to the end (`end` is `ok`), `gen.py` writes one case, and `compare.py` reads what the machine made of it.

| What | How |
|---|---|
| The state afterwards: x0 to x30, `sp`, both halves of v0 to v7 and v16 to v31, `TPIDR_EL0`, and the 256 bytes of memory | `summary` of `Harness.antt` lists them, `antt nf` computes the list, and `compare.py` compares it with `out` and `memout` of the vector. A register that the vector doesn't name is 0, and `sp` starts at `0x300000001080` |
| Where control goes | `destination64` against the `pc` of `out`. A target of 2 ^ 48 or more is left out: the processor ignores its top byte, and `CanExecute64` is false |
| The flags | The vector's flags go in as the one of nine sources that gives them, and a vector with one of the other seven that reads the flags is left out. After an instruction that sets them, `flags_nzcv` of the machine's source is `out`'s. After one that doesn't, the source is the same |
| What the access is | The kind and the size of `access_of64`, and, for a store or an atomic, that every byte that changed is inside it |
| `MayGive64` | For an instruction that takes a `result` (the counts of bits, and the floats), the result of the processor goes in, and `AnTT` checks the claim `MayGive64 inst state result` |
| `CanExecute64` | AnTT checks the claim `CanExecute64 inst next state` for every vector that ran |

A vector that faulted is not run: what faults is for `CanExecute64`, and `compare.py` doesn't read it. The faults file of each class was read once, and every `SIGBUS` in it was a stack pointer that is not aligned, an atomic, acquire or release access that is not, or an indirect branch to a target that is not a multiple of 4.

## What it leaves out

`CanExecute64` is false of some vectors that the processor ran, and that is wanted. `gen.py` makes no claim of it for them, and says how many:

- 72 atomic, `ldar` and `stlr` accesses of the vectors are not naturally aligned, and don't cross a 16-byte boundary, where the processor runs them (LSE2). The model faults on them.
- 24 indirect branches (`blr`, `br`, `ret`) go to a target with the top byte set, which the processor ignores.

Every other vector that ran has its claim, and AnTT accepts all of them.

## The mutation test

`run.sh` is only worth what it catches. Three changes of `Machine64.antt` that were made and undone: the carry of `sbc` taken the other way, `smulh` without one of its two corrections, and `movn` off by one, each fail on the first vector of their instruction.
