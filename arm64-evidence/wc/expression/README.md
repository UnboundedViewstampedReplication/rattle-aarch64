# WC10. Arithmetic expressions

**Proved for every expression of constants, sums, differences and
products, for all arguments.** The compiled code is well formed, keeps
the calling convention and returns the expression's value. An expression
has up to eight `u64` arguments and may nest in any way. Each operator
wraps modulo 2^64.

[Expression.compile](../src/Expression.antt) is a small compiler written
for this check. It is not the one that builds Rattle programs. For
`(a + 3) * (b - a) - c * 65537` it gives

| Word | Instruction |
| --- | --- |
| `d2800069` | `mov x9, #3` |
| `8b090009` | `add x9, x0, x9` |
| `cb00002a` | `sub x10, x1, x0` |
| `9b0a7d29` | `mul x9, x9, x10` |
| `d280002a` | `mov x10, #1` |
| `f2a0002a` | `movk x10, #1, lsl #16` |
| `9b0a7c4a` | `mul x10, x2, x10` |
| `cb0a0120` | `sub x0, x9, x10` |
| `d65f03c0` | `ret` |

Arguments stay in X0 to X7. Other values go to seven temporaries, X9 to
X15. An expression that needs more of them pushes to the stack, 16 bytes
each. `a + b` and `42` compile to the words of [WC06](../exit/README.md).

## What is proved

| Part | Theorem | Statement |
| --- | --- | --- |
| Well-formedness | [ExpressionWords.well_formed](../src/ExpressionWords.antt) | Rattle's assembler gives each instruction four bytes, the decoder gives the instruction back, and it is one that [WC03](../README.md#wc03-reserved-register-and-stack) allows. |
| ABI and result | [ExpressionCorrect.correct](../src/ExpressionCorrect.antt) | In every call that meets the [WC05 convention](../README.md#wc05-darwin-processor), each step can run. However the steps go, the code returns to the caller with the expression's value in X0 and SP restored. |
| ABI on the way | the same, by [Kept](../src/ExpressionRun.antt) | In every state from the entry to the return, X17 to X30 and V0 to V31 have their values from the entry, SP is a multiple of 16 inside the frame, and all memory outside the frame is unchanged. The frame is 16 bytes for each push. |
| Access | [ExpressionCorrect.own_frame](../src/ExpressionCorrect.antt) | The code needs access to no memory but its frame. |
| Meaning in MIR | [ExpressionSource.means](../src/ExpressionSource.antt) | `fn f(a: u64, …) -> u64` with one wrapping operation for each operator denotes a return of the same value. |
| Rattle's semantics | [ExpressionImplements.implements](../src/ExpressionImplements.antt) | If the code has no pushes, it implements that function by `RattleFunction.Function.Implements`, the statement that a backend proves of a function. The program and the image are any that have it, with these words at its entry. |
| With pushes | [ExpressionStacked.implements](../src/ExpressionStacked.antt) | The same for every expression, on the processor of [WC09](../compose/README.md#the-stack). That is WC05's with one more condition at a call: the stack that the function needs is free. |
| The premises | [ExpressionExample](../src/ExpressionExample.antt) | They can be met. Every expression whose code is at most 256 MiB, with at most 8 MiB of pushes, has a program, an image and a call for any arguments. |

## In an emulator

[emulate.py](emulate.py) has AnTT compile 468 expressions, most of them
random, and runs the words in [Unicorn](https://www.unicorn-engine.org),
which shares nothing with the model of the proofs. In 9,360 calls the
results equal those of Python's integers. X17 to X30, V0 to V31, SP and
the memory outside the frame are unchanged. The 37 expressions that push
use exactly the stack that `stack_slots` says, up to 528 bytes.

## Altered versions

[changed.py](changed.py) changes one thing and runs the checker on it. A
rejection says that the proof fails, not which call goes wrong.

| Change | Checker |
| --- | --- |
| Nothing | accepts |
| `sub` with its operands swapped, or a product that adds X15 | rejects `computes` |
| A sum that does not wrap | rejects `apply_small` |
| The last 16 bits of a constant left out | rejects `constant_runs` |
| X18 or X19 as a temporary | rejects `temporary_plain` |
| The right operand in the left one's temporary | rejects `left_stays` |
| A push of 8 bytes | rejects `encoded_push` |
| A pop before the right operand, or one push too few counted | rejects `code_runs` |
| No `ret` | rejects `correct` |
| Strict addition, or swapped operands, in MIR | rejects `assigns` |
| Half the stack asked of the caller | rejects `room` |
| One bit of a sample's words | rejects `mixed_words` |

## What stays conditional

- **Room on the stack.** Code that pushes needs 16 free bytes for each
  push, and the caller has to see to that. WC05's entry does not promise
  it, so on that processor `implements` covers only code without pushes.
  `correct` also asks that the stack ends by 2^48 if there are pushes.
- **Loading.** The words have to be in the image at the entry, and end
  within the first 2^64 bytes. [WC04](../macho/README.md) proves that for
  a linked Mach-O file with a model of the loader.
- **The production compiler.** It may choose other instructions for the
  same expressions, and nothing here is about its output.
- **Other arithmetic.** Division, shifts, bit operations, comparisons,
  other integer types and overflow checks are not covered.
- Nothing ran on an Apple processor here. [WC12](../oracle/README.md)
  compares the model with one on these kinds of instruction, but its
  `stp` and `ldp` don't move SP as a push and a pop do.

## Reproduce

From the view used for [WC03](../README.md#wc03-reserved-register-and-stack),
with `ANTT` set to an absolute checker path and `PYTHON` to a Python that
has `unicorn==2.1.4`. It starts from an empty cache and takes about a minute
and a half on four cores.

```sh
bash ../arm64-evidence/wc/expression/check.sh
```

The [record](../records/expression.txt) has 191 declarations, with no
holes and none rejected, the 16 controls and the emulator's result.
