# WC07. Unsigned maximum across branches

**Proved for every pair of `u64` values, equal ones included.** The code
is six words with a conditional branch and two paths to one `ret`.

[Try the tie case on Apple Silicon](../../../community/maximum/README.md).
The example adds a second return value to show which path ran. The proof
here applies to the original code below.

| Address | Word | Instruction |
| --- | --- | --- |
| +0 | `eb01001f` | `cmp x0, x1` |
| +4 | `54000043` | `b.lo +8`, to +12 |
| +8 | `14000003` | `b +12`, to +20 |
| +12 | `d2800000` | `mov x0, #0` |
| +16 | `8b010000` | `add x0, x0, x1` |
| +20 | `d65f03c0` | `ret` |

They are the instructions of `max_u64_code` in
[wcygan/rattle](https://github.com/wcygan/rattle/blob/02ea19c125823f1d4cf46880b03e409fd852e521/rattle/compiler/backend/refinement/arm64/src/ControlFlow.antt),
proved here over this tree's decoder and semantics.

## What is proved

| Theorem | Statement |
| --- | --- |
| [Maximum.maximum](../src/Maximum.antt) | In every call that meets the [WC05 convention](../README.md#wc05-darwin-processor), each step can run. However the steps go, the code returns `max a b` to the caller. SP, X18 through X29, the low halves of V8 through V15 and all of memory are as they were. |
| [MaximumSource.implements](../src/MaximumSource.antt) | The words implement `fn max(a: u64, b: u64) -> u64 { if a < b { b } else { a } }` by `RattleFunction.Function.Implements`, the statement that a backend proves of a function. The function is written as MIR. The program and the image are any that have it, with these words at its entry. |
| [MaximumConditions.judged](../src/MaximumConditions.antt) | Of the 14 conditions that the model decodes, `b.lo` and `b.ls` give the maximum of all pairs. For each of the other 12 there is a pair for which the code returns the smaller number. |
| [MaximumConditions.refused](../src/MaximumConditions.antt) | With one of those 12 in the branch and its pair as arguments, every run returns below the maximum. |
| [MaximumExample](../src/MaximumExample.antt) | The premises can be met. An image with these 24 bytes and a program with this function have such a call for any two numbers. |

`b.ls` branches on equality too. The code then returns the second number,
which is the same as the first, so that change leaves the result right.

## Altered branches

[controls.py](controls.py) states the same theorem with another branch
and runs the checker on it.

| Change | Checker |
| --- | --- |
| Nothing | accepts |
| Each of the 12 conditions that fail | rejects `below_is_maximum`, and with it `maximum` |
| `b.ls` | accepts, as `judged` says it should |
| One bit of the branch's word | rejects `decoded` |
| One bit of the branch in the example's image | rejects `code` |
| `b.hs` in the image and in its proof | rejects `code` |

## Limits

- The code has to end within the first 2^64 bytes.
- These are given words, not output of the Rattle compiler, which may
  choose others for the same function.
- `Implements` is about one call in one thread. WC05 has the limits of
  the convention.
- The words were not run on a Mac for this check. [WC12](../oracle/README.md)
  compares the model with an Apple M2 Max on these six kinds of
  instruction, with `b.eq` as the conditional branch.

## Reproduce

From the view used for [WC03](../README.md#wc03-reserved-register-and-stack),
with `ANTT` set to an absolute checker path. It starts from an empty cache
and takes under a minute.

```sh
bash ../arm64-evidence/wc/max/check.sh
```

The [record](../records/maximum.txt) has 89 declarations, with no holes and
none rejected, and the 17 controls.
