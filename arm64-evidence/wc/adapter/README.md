# A foreign call with an argument on the stack

`fn nine(a, b, c, d, e, f, g, h: u64, i: u32) -> u64` is a C function. Rattle
passes six words in registers, so `g`, `h` and `i` come to the adapter on the
stack. C takes eight in registers, so `i` goes on C's stack. This checks the
adapter that Rattle's link writes for that call, `app::nine::adapter`: its 35
words, of which 34 run.

**The theorem is about the adapter alone. `nine` is trusted** to do what the
premise `Returned` says. The stub that leads to it is not covered.

| Theorem | Statement |
| --- | --- |
| [`enters`, `at_callee`](../src/Adapter.antt) | The adapter reaches `nine`'s stub with `a` to `f` in X0 to X5, `g` and `h` in X6 and X7, the low 32 bits of `i` at SP, SP a multiple of 16, the address after the `bl` in X30 and the caller's memory unchanged. |
| [`leaves`, `done`](../src/Adapter.antt) | After `nine` returns, the adapter returns to its caller with the result in X9, as Rattle takes it, and with SP, X29 and X30 as they were. |
| [`can_return`](../src/Adapter.antt), [`example_entered`](../src/AdapterCases.antt) | The premises hold together. |

The premises, by name:

| Premise | Says |
| --- | --- |
| `Code` | The image has the words where the adapter starts. |
| `Entry` | The check against the stack's limit in X27 passes, SP is a multiple of 16 with 192 bytes below it, `bl` goes to the stub, and the stack holds `g`, `h` and `i`. |
| `Returned` | `nine` comes back after the `bl` with SP and X29 as they were and the 16 bytes at X29 unchanged. |
| rights | The thread may read and write from 192 bytes below SP to 24 above it. |

A step is the repository's decoder and A64 execution. It is the step of the
other proofs here without their list of instructions, so it does not say that
the float stores keep X18. With one argument on the stack, the conventions of
Apple and AAPCS64 put it in the same place. The words come from a linked
Linux arm64 executable and are listed in the proof, not read from a file.
Nothing ran on a Mac.

From the view described in [the parent README](../README.md), with a built
checker:

```sh
ANTT=/path/to/antt bash ../arm64-evidence/wc/adapter/check.sh
```

It checks from an empty cache, then that the checker refuses a ninth argument
that keeps its upper half, a result taken from X1 and a word that passes the
ninth argument with 64 bits.
