# Reuse one optimized object from mixed callers

[mixed.py](mixed.py) compiles [a small dependency](mixed-example/helper.rs)
once at O3 and links that one object under baseline and O3 callers. It compares
the programs with merged builds and with rustc, then checks which old objects
the linker refuses after an edit. All builds are **unproved**.

Run from the repository root on Apple Silicon with Python 3.11 or later, the
Xcode command line tools and rustc. Use a trusted native [hosted
compiler](ARCHIVE.md) with the library sources from the same installation, and
a new output directory. With the Homebrew package that is

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
python3 -B macos/hosted/test_mixed.py
python3 -B macos/hosted/mixed.py "$kit/bin/rattle-host" \
  --library "$kit/share/rattle/library" -o "$PWD/mixed-objects"
```

## What has to link

Two crates, `left` and `right`, have [the same source](mixed-example/caller.rs).
Each calls a generic function, an inline one, a plain one, one that calls back
through a `dyn`, and one whose allocation the caller frees. Every crate of the
program and of the library is compiled by itself.

| Application | Callers | Dependency and library | Expected |
|---|---|---|---|
| baseline | both baseline, both O3, or one of each | O3 | links and runs |
| O3 | both O3 | O3 | links and runs |
| O3 | at least one baseline | O3 | refused, since a baseline object records no version of its bodies |
| baseline | both baseline | baseline | the same ELF bytes as `build --baseline` |

The merged builds are `build --baseline`, `build -O3` and one
`object -O3 --whole-program` for all crates. Every program has to print rustc's
answer for 17 inputs, with nine numbers from each caller. The bytes of
`helper::plain` have to be the same whether both callers are baseline or one is
O3, and to differ from the baseline build's.

## What has to be refused

An O3 object holds copies of the bodies below it, so it records a version of
each file of bodies that it read. A baseline object records only interfaces.
Each edit below rebuilds the dependency alone.

| Edit of the dependency | Baseline callers | O3 callers, given all bodies | O3 callers, given exported bodies |
|---|---|---|---|
| Generic body | link | refused | refused |
| Inline body | link | refused | refused |
| Private body | link | refused | link |
| Order of a struct's fields | refused | refused | refused |

A program that links after an edit has to print what rustc gives for the edited
source, so an old copy can't go unnoticed. With one caller of each kind, the
refusal has to name the O3 one. Compiling only that caller again has to repair
the program.

These have to be refused for a missing version or body:

* O3 callers over a baseline object of the same, unchanged dependency.
* Any caller, if the dependency's object is not linked.
* An O3 caller compiled without the dependency's bodies.
* A whole-program object given only the dependency's exported bodies.

Each refusal has to exit with 1, give the expected reason and leave no output.

## Recorded run

[mixed-results.json](mixed-results.json) is one complete run on an Apple M2 Max
with macOS 27.3, using the published 0.3.0 hosted compiler and its library
sources. All 17 programs matched rustc on the 17 inputs and all 22 refusals
gave the expected reason. The merged and separate baseline ELF files were
identical. The merged and separate O3 files differed and gave the same results.
One program, a baseline application with both callers at O3, needed `writer.py`.

The [workflow](../../.github/workflows/mac-mixed.yml) repeats the check on a
hosted macOS 26 runner. It has no result yet, since no runner was available.

## Limits

* The compiler's Mac writer puts the system call stubs between the code and the
  next segment, and refuses a program whose code ends too close to it with `no
  room for the stubs after the code`. This depends on the size of the code, not
  on the mix of objects. For such a program only, the check uses
  [writer.py](writer.py), which gives the stubs their own section. The report
  names the writer of each program. For all others the two writers have to
  agree byte for byte.
* Exported bodies hold the absolute path of their source. The same source in
  another folder counts as another version.
* The inputs and the example are finite. No theorem covers these programs. Quick
  callers and other option combinations are in the [mode check](MODES.md).
