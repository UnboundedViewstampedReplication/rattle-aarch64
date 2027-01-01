# Which Rattle by Example lessons compile on Apple Silicon?

## One guest and no chairs

In the [Functions lesson](https://rattlebyexample.com/functions.html),
`smaller` promises the smaller of two numbers. The program tries 12 guests
and 8 chairs and prints `Limit: 8`. What happens if you reverse the comparison
and leave the promise alone?

On an M2 Max with macOS 27.3 and Homebrew 0.4.1, the original built with
`Program MIR checked` and printed the expected line. Changing only `<` to
`>` stopped the build. Rattle found a different input on its own. With
one guest and zero chairs, the edited function offered one seat. The
contract requires zero. No executable was produced for that version.

To repeat this one lesson from the Rattle ARM64 repository root, use Git,
Python 3.8 or later and `rattle-mac` 0.4.1 on your path.

```sh
work=$(mktemp -d)
git init -q "$work/guide"
git -C "$work/guide" fetch --depth=1 https://github.com/drpaneas/rattlebyexample.git \
  9134a74ce0c38f2eff424023d7138f126b6b898f
python3 -B community/by-example/functions.py "$work/guide"
```

[functions.py](functions.py) checks the source digest before building.
It expects the specific counterexample from 0.4.1. A different diagnostic
will stop the script for inspection. The proof covers the program’s
intermediate representation. We tested the Mac executable separately.

## Three characters, eight bytes

[Bahram Joharshamshiri](https://github.com/drpaneas/rattlebyexample/issues/13#issuecomment-8257570734)
pointed out that the Reading files example needs a file in its working
directory. What does it count when the text contains more than ASCII?

On an M2 Max with Homebrew 0.4.2, the unchanged lesson printed `6 bytes`
for `hello` followed by a newline and `8 bytes` for `éπ🌍` without a newline.
Those three characters take 2, 2 and 4 bytes in UTF-8. An empty file gave
`0 bytes`. A missing file and invalid UTF-8 returned 1. Omitting the path
returned 2 and printed the usage message.

From this repository’s root with `rattle-mac` on your path, run

```sh
work=$(mktemp -d)
git init -q "$work/guide"
git -C "$work/guide" fetch --depth=1 https://github.com/drpaneas/rattlebyexample.git \
  9134a74ce0c38f2eff424023d7138f126b6b898f
python3 -B community/by-example/reading_files.py "$work/guide"
```

The [check](reading_files.py) verifies the lesson source against its digest,
builds it once with `--unproved`, then checks both output streams and the exit
code for each input. It runs the executable in a temporary directory.

## The full guide on 0.4.0

All 46 programs in Panagiotis Georgiadis’s [Rattle by Example](https://rattlebyexample.com/)
linked as ARM64 Mac executables. All 18 libraries compiled to MIR, the compiler’s
intermediate representation. The other 14 lessons are excerpts from larger
projects. We skipped those. [See the result for each lesson](results.tsv).

We used the original code in the [pinned guide](https://github.com/drpaneas/rattlebyexample/tree/9134a74ce0c38f2eff424023d7138f126b6b898f)
on an M2 Max with macOS 27.3 and the Homebrew 0.4.0 kit
(`SOURCE` was `5a723b4d9c41cd1f26352377e745a986bdce3219`).
The guide’s [Linux run](https://github.com/drpaneas/rattlebyexample/blob/9134a74ce0c38f2eff424023d7138f126b6b898f/content/rattle/suite.txt)
uses a different compiler.

## Repeat the check

From this repository’s root with Git, Python 3.8 or newer and the
[Mac kit](../../macos/package/dev/README.md), run

```sh
work=$(mktemp -d)
git init -q "$work/guide"
git -C "$work/guide" fetch --depth=1 https://github.com/drpaneas/rattlebyexample.git \
  9134a74ce0c38f2eff424023d7138f126b6b898f
python3 community/by-example/check.py "$work/guide" "$(brew --prefix rattle-arm64)/libexec" > "$work/results.tsv"
diff -u community/by-example/results.tsv "$work/results.tsv"
```

[The script](check.py) reads the lesson JSON directly from Git. It gives each
crate 15 seconds. For programs it calls `rattle-mac --unproved` and checks
the Mach-O header. For libraries it calls `rattle-bootstrap mir` and checks
for nonempty output. It includes the test functions in `testing` and
`missed-by-tests` with `--tests`.

In this earlier run no programs or tests ran. We checked no proofs and did not apply the guide’s
deliberate edits. For example, compiling [Tests and contracts](https://rattlebyexample.com/testing.html)
here tells us nothing about whether a call to `half(7)` would be rejected.
