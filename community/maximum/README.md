# Same maximum, different path

When both arguments are 7, how do you tell which one a function returned?
Checking the result alone cannot distinguish the two paths. This small
Apple Silicon program returns a second value that records whether the
conditional branch was taken.

On macOS 26 or newer with the Xcode command line tools, start at the
repository root. No Rattle build is needed.

```sh
cd community/maximum
out=$(mktemp -d)
xcrun clang -arch arm64 -mmacosx-version-min=26.0 -O2 -Wall -Wextra -Werror check.c branches.S -o "$out/max"
"$out/max"
```

The program prints the numbers in hexadecimal. The final two columns
say whether the branch was taken. A discrepancy gives a nonzero exit.

| First input | Second input | Both results | b.lo | b.ls |
| --- | --- | --- | --- | --- |
| 7 | 7 | 7 | no | yes |
| 6 | 7 | 7 | yes | yes |
| 7 | 6 | 7 | no | no |

On an M2 Max with macOS 27.3 both versions returned the correct unsigned
maximum on all seven pairs, including cases with bit 63 set. They took
different paths on all three ties. See the [inputs](check.c) and the
[two functions](branches.S).

The [AnTT proof](../../arm64-evidence/wc/max/README.md) covers the original
six words and the branch condition variants described there. The functions
here have separate returns to report the path in X1. They are instrumented
examples. That proof does not cover these modified functions.

## Try another compiler

Compile unsigned maximum in your own project. The [seven fixed input pairs](cases.tsv)
are unsigned 64-bit hexadecimal values with the expected maximum. Run all
seven, then [share the result](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml)
and the linked instructions that select the answer. If you record a path,
say exactly what “taken” or “selected” means in your implementation. A
conditional select can compute the maximum without a branch. Identify which
facts you observed and which follow from a proof.
