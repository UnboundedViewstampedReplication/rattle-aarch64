# WC09. Two functions in one simulation

**Proved: a caller and the `add` of [WC06](../exit/README.md) run as one,
from the caller's entry to its return, for all `u64` values.** The proof of
`add` is used as it stands.

```rust
fn add(a: u64, b: u64) -> u64 { a.wrapping_add(b) }
fn add_three(a: u64, b: u64, c: u64) -> u64 { add(b, c).wrapping_add(a) }
```

| Address | Word | `add_three` |
| --- | --- | --- |
| +0 | `a9be7bfd` | `stp x29, x30, [sp, #-32]!` |
| +4 | `910003fd` | `mov x29, sp` |
| +8 | `f9000bf3` | `str x19, [sp, #16]` |
| +12 | `aa0003f3` | `mov x19, x0` |
| +16 | `aa0103e0` | `mov x0, x1` |
| +20 | `aa0203e1` | `mov x1, x2` |
| +24 | `94000000` + distance | `bl add` |
| +28 | `8b130000` | `add x0, x0, x19` |
| +32 | `f9400bf3` | `ldr x19, [sp, #16]` |
| +36 | `a8c27bfd` | `ldp x29, x30, [sp], #32` |
| +40 | `d65f03c0` | `ret` |

`add` may be anywhere that `bl` can reach, before or after.

## What is proved

| Part | Theorem | Statement |
| --- | --- | --- |
| Arguments | [AddThreeCall.passes](../src/AddThreeCall.antt) | At the first word of `add`, X0 and X1 hold `b` and `c`, and the rest of the [WC05 convention](../README.md#wc05-darwin-processor) for a call holds too. |
| Return | [AddThreeCall.exits](../src/AddThreeCall.antt) | The caller adds `a`, which waited in X19, to what `add` returned, and goes back to its own caller with the sum. |
| Preserved state | the same | SP, X18 through X29 and the low halves of V8 through V15 are as they were at the caller's entry. |
| All runs | [AddThreeRun.add_three](../src/AddThreeRun.antt) | In every valid call each step can run. However the steps go, through both functions, the code returns `(a + b + c) % 2^64`. No byte of memory has changed outside 24 bytes of the caller's frame. |
| The caller and its source | [AddThreeCaller.caller](../src/AddThreeCaller.antt) | The eleven words implement `add_three` by `RattleFunction.Function.Implements`, around **any** code of `add`. |
| Both in one | [Linked.linked](../src/Linked.antt) | A `WholeSimulation` of both functions' MIR and both functions' code, made by the repository's `functions_compose` from the two proofs. No call is left assumed. |
| Not empty | [LinkedExample](../src/LinkedExample.antt) | An image with these 52 bytes and a program with both functions have a valid call for any three numbers. Its first state meets all that the simulation assumes. |

The first three need nothing of `add` but its signature and the convention.

## The stack

The caller needs 32 free bytes below SP. WC05's entry only says that SP is
inside the stack. Darwin has a guard page and no register with the limit, so
the code can't test it, and the caller has no proof on the WC05 processor as
it is. [Stacked](../src/Stacked.antt) is that processor with one more
condition at a call: the stack that the callee needs is free. Steps and
returns are the same. The caller gives `add` what is left below its frame.

## Altered versions

[wrong.py](wrong.py) changes one thing and runs the checker on it.

| Change | Checker |
| --- | --- |
| Nothing | accepts |
| `a` waits in X9, which a callee may change | rejects `resumes` |
| `mov x0, x2`, or X0 not set for the call | rejects `passes` |
| X19 reloaded from `[sp, #8]` | rejects `step9` |
| 16 bytes freed and not 32 | rejects `step10` |
| `add x0, x0, x0` after the call | rejects `step8` |
| `add(a, b)` in MIR, or the difference | rejects `means` or `then_adds` |
| 16 bytes of stack for the caller, or an `add` that needs 16 too | rejects `each` |
| `bl` one word further, also with its proof changed | rejects `code` |
| One bit of `add` in the example's image | rejects `addition` |

## What stays conditional

- **The 32 bytes of stack.** They are a premise. What happens at the guard
  page is not modelled.
- **Loading.** The theorems ask that the image has the words.
  [WC04](../macho/README.md) proves that for a Mach-O file with a model of
  the loader, and is not joined to these two functions.
- The words were written for this check. They are not output of the Rattle
  compiler, which may choose others.
- As in WC05, arguments and results are `u64` and are in registers.
- Nothing ran on an Apple processor here.

## Reproduce

From the view used for [WC03](../README.md#wc03-reserved-register-and-stack),
with `ANTT` set to an absolute checker path. It starts from an empty cache
and takes under a minute.

```sh
bash ../arm64-evidence/wc/compose/check.sh
```

The [record](../records/compose.txt) has 202 declarations and the 15 of
`Addition`, with no holes and none rejected, and the 14 controls.
