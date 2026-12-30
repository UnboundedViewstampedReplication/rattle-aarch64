# Which Rattle by Example lessons compile on Apple Silicon?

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

No programs or tests ran. We checked no proofs and did not apply the guide’s
deliberate edits. For example, compiling [Tests and contracts](https://rattlebyexample.com/testing.html)
here tells us nothing about whether a call to `half(7)` would be rejected.
