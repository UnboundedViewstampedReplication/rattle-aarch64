# Same maximum, different path

[C++ source](which-seven.cpp) · [Rattle and Rust test](TIES.md) · [Browser demo](https://parasxos.github.io/rattle-arm64/seven.html)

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

In [one recorded run](observed.txt) on an M2 Max with macOS 27.3, both versions returned the correct unsigned
maximum on all seven pairs, including cases with bit 63 set. They took
different paths on all three ties. See the [inputs](check.c) and the
[two functions](branches.S).

The [AnTT proof](../../arm64-evidence/wc/max/README.md) covers the original
six words and the branch condition variants described there. The functions
here have separate returns to report the path in X1. They are instrumented
examples. That proof does not cover these modified functions.

## Which seven does C++ keep?

[Change either integer in your browser](https://parasxos.github.io/rattle-arm64/seven.html)
or compile [which-seven.cpp](which-seven.cpp) in this directory.

```sh
out=$(mktemp -d)
c++ -std=c++17 -O2 which-seven.cpp -o "$out/seven" && "$out/seven"
c++ -std=c++17 -O2 -S which-seven.cpp -o "$out/seven.s"
```

With two integers `a = 7` and `b = 7`, [the two argument version of
`std::max`](https://eel.is/c++draft/alg.min.max#10) returns a reference to
`a`. The expression `a > b ? a : b` selects `b`. Set `a = 8` **after**
binding both references and they read 8 and 7.

On an M2 Max with Apple Clang 21.0.0 at `-O2`, both functions load the
integers and compare them with `cmp w8, w9`. The addresses are still
in `x0` and `x1`. Here is the instruction that returns one of them.

| Function | Instruction | On a tie |
| --- | --- | --- |
| `via_max` | `csel x0, x1, x0, lt` | `x0`, the address of `a` |
| `via_gt` | `csel x0, x0, x1, gt` | `x1`, the address of `b` |

Both conditions are false on a tie. The registers have swapped places.
For a language without references, [run the tagged comparison](TIES.md)
to make the choice observable on seven pairs of unsigned integers.

## Try another compiler

[Try the C challenge in your browser](https://parasxos.github.io/rattle-arm64/seven.html#compare).
Pick another ARM64 compiler with the same source and `-O2`, then
share the Compiler Explorer link on [GitHub](https://github.com/parasxos/rattle-arm64/issues/85)
or [LinkedIn](https://www.linkedin.com/feed/update/urn:li:activity:7543964162108948480/). No local build is needed.

Can your compiler pick the larger of two unsigned 64-bit numbers without a
branch? On macOS or Linux with Python 3 and a native C99 compiler,
run this from the repository root. No Rattle build is needed.

```sh
python3 -B community/maximum/report.py
```

Look for `7/7 matched`. The [report](report.py) builds the C example in
a temporary directory. It prints the first difference, if any, and tries
to show the linked function with `otool` or `objdump`. To switch compilers,
add `--cc clang` or `--cc gcc`.

Nothing is uploaded. Review the output first, then
[share your comparison](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml&title=%5BResult%5D%20Unsigned%20maximum).
Include your CPU model, any virtualization or translation, and local changes.
An exact match is useful too. A result alone cannot distinguish the two sevens.

### Build manually or supply another implementation

Start at the repository root. The [example](maximum.c)
and [comparison tool](compare.c) build separately so you can swap in your own function.

```sh
cd community/maximum
out=$(mktemp -d)
cc -std=c99 -O2 -c maximum.c -o "$out/max.o"
cc -std=c99 compare.c "$out/max.o" -o "$out/check"
"$out/check" < cases.tsv
```

Look for `7/7 matched`. The [seven cases](cases.tsv) include three ties
and values with the top bit set. To try another language, replace `max.o`
with an object exporting `uint64_t maximum(uint64_t, uint64_t)` with the C
calling convention, then link and run again.

With `<` in place of `>` the example picks the smaller value. The comparison
reports differences in cases 2, 3, 5 and 6 and exits with status 1. A bad
header, row format or row count gives status 2.

### See which input wins

Find `_maximum` with `otool -tvV "$out/check"` on macOS, or `maximum` with
`objdump -d "$out/check"` on Linux. On Apple Silicon with Apple Clang 21
at `-O2`, the example gave

```asm
cmp  x0, x1
csel x0, x0, x1, hi
ret
```

The test is unsigned greater than. On a tie it is false, so this build
chooses the second input without a branch. The return value alone cannot
tell you that.

[GCC 13.3 on ARM64 Linux](https://github.com/parasxos/rattle-arm64/issues/82)
also chose the second input, with the comparison reversed.

```asm
cmp  x1, x0
csel x0, x1, x0, cs
ret
```

Here `cs` tests whether the second input is at least the first, unsigned.
On a tie the condition holds and `csel` selects `x1`. Both versions return
the same number. C only requires that number. Can another compiler keep the
first input and still pass all seven cases?

[Report your comparison](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml&title=%5BResult%5D%20Unsigned%20maximum).
Include the CPU, OS, compiler version, source revision, commands, number
of matches, differences and skips, and the linked instructions that pick
the result. Give the first difference if there is one. Say which facts
you observed and which follow from a proof. Your implementation can stay
in your own repository.
