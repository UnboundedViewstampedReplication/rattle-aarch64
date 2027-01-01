# WC06. Constant exit and addition

**Proved: every run of the first two words as `main` exits with status 42,
and the other two add any pair of `u64` values.** The proof of the exit
starts with the words in place and `main` just called.

| Function | Address | Word | Instruction |
| --- | --- | --- | --- |
| `main`, `answer` | +0 | `d2800540` | `mov x0, #42` |
| | +4 | `d65f03c0` | `ret` |
| `add` | +0 | `8b010000` | `add x0, x0, x1` |
| | +4 | `d65f03c0` | `ret` |

They are the words of `main_42` and `add_u64` in
[wcygan/rattle](https://github.com/wcygan/rattle/blob/02ea19c125823f1d4cf46880b03e409fd852e521/rattle/compiler/backend/refinement/arm64/src/Stage0.antt),
proved here over this tree's decoder and semantics.

## What is proved

| Theorem | Statement |
| --- | --- |
| [Exit42.allowed](../src/Exit42.antt) | Whatever a run of the process shows at any time is a behavior that MIR allows for `fn main() -> u8 { 42 }`, by `RattleBehavior.Behavior.Allows`. |
| [Exit42.exits_42](../src/Exit42.antt) | Every run has ended with status 42 at its third step, with no system call before. `execution` shows that there is such a run. |
| [Addition.addition](../src/Addition.antt) | In every call that meets the [WC05 convention](../README.md#wc05-darwin-processor), each step can run. However the steps go, the code returns `(a + b) % 2^64` to the caller. SP, X18 through X29, the low halves of V8 through V15 and all of memory are as they were. |
| [Addition.implements](../src/Addition.antt) | The words implement `fn add(a: u64, b: u64) -> u64 { a.wrapping_add(b) }` by `RattleFunction.Function.Implements`, the statement that a backend proves of a function. The program and the image are any that have it, with these words at its entry. |
| [Constant.implements](../src/Constant.antt) | The same for `fn answer() -> u64 { 42 }` and the first two words. |
| [TwoWordsExample](../src/TwoWordsExample.antt) | The premises can be met. An image with these 16 bytes and a program with both functions have a call of `add` for any two numbers, and there is a start of `main`. |

[Implementing](../src/Implementing.antt) turns a run of any code at this
boundary into `Implements`, for a function of `u64` arguments whose MIR
only computes a number. [OneWrite](../src/OneWrite.antt) covers any
instruction that writes X0, followed by `ret`.

## On Apple Silicon

[native.py](native.py) takes the four words from the checked files. The
first two are the whole `main` of a program, and are read back at the entry
that `LC_MAIN` names. The [record](../records/native.txt) is from an Apple
M2 Max with macOS 27.3.

| Words | Result |
| --- | --- |
| `d2800540 d65f03c0` as `main` | status 42 |
| `main` with 0, 1, 43, 255, 256, 298 or 65535 for 42 | the low byte of the number |
| `8b010000 d65f03c0` called from C | the sum modulo 2^64 for 100,121 pairs, 49,752 of them past 2^64 |

## Altered versions

[altered.py](altered.py) changes one thing and runs the checker on it.

| Change | Checker |
| --- | --- |
| Nothing | accepts |
| `mov x0, #43`, or `mov x1, #42` | rejects `loads` |
| `main` returns 43 in MIR | rejects `allowed` |
| The status is the low byte of X1 | rejects `states` |
| Another register in the add's word, `add x0, x0, x0`, or `sub x0, x0, x1` | rejects `adds` |
| A sum that does not wrap | rejects `sum_fits` |
| `a - b` in MIR | rejects `means` |
| One bit of either function in the example's image | rejects `constant_code` or `addition_code` |

## What stays conditional

- **Loading.** `Exit42.Entered` asks that the image has the two words at
  `main`, that they end within the first 2^64 bytes, that SP is a multiple
  of 16, and that the caller's address in X30 is not one of the two words.
  [WC04](../macho/README.md) proves the first two for a linked Mach-O file
  with a model of the loader. No proof says that macOS loads it so.
- **The caller of `main`.** The process ends with the low byte of X0 when
  `main` is back at X30. That is a rule of the model. The table above
  agrees with it, and it is not proved of dyld, `exit` or the kernel.
- `Implements` is about `u64` results, as WC05 is. The `u8` result of
  `main` is only in the theorems on the process.
- The words are given, not output of the Rattle compiler, which may choose
  others for the same functions.

## Reproduce

From the view used for [WC03](../README.md#wc03-reserved-register-and-stack),
with `ANTT` set to an absolute checker path. It starts from an empty cache
and takes under a minute.

```sh
bash ../arm64-evidence/wc/exit/check.sh
```

The [record](../records/exit.txt) has 97 declarations, with no holes and
none rejected, and the 12 controls. On Apple Silicon, from the repository
root, run `python3 -IB arm64-evidence/wc/exit/native.py`.
