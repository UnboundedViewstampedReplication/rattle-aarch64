# Does Maraca’s overflow test run on Apple Silicon?

Yes. [Maraca’s starter project](https://github.com/apenugon/maraca/blob/ad70537ad38947726a5d8cc9ec9b6124e18264c8/src/main.rs#L1348)
expects `checked_add(i64::MAX, 1)` to return `None`. Change that expectation
to `Some(0)` and the same test panics.

## Run the starter app

With Python 3.11 or newer and `rattle-mac` 0.4.0 on PATH, point
[run-app.py](run-app.py) at a trusted project from `maraca new hello_rattle --bin`.

```sh
python3 -IB community/maraca/run-app.py /path/to/hello_rattle
```

The script reads `maraca.toml` and builds `src/main.rt`. If the first line
specifies only `x86_64-linux` as in the starter, it adds `aarch64-linux` in
a temporary copy alongside the original specs and proofs. With both targets
already listed it builds directly from your checkout. The program runs in
the project directory. Arguments after the directory go to the program.

On an M2 Max with macOS 27.3 and Homebrew 0.4.0, the starter printed

```text
hello from hello_rattle — verified checked_add(2, 3) = 5
```

It exited 0. The compiler reported `Program MIR checked` and reused all
seven library proof records. The verdict excludes the Mac executable.
Without cached records, checking the libraries can take an hour.
To skip all proofs, pass `--unproved` before the project path. The word
`verified` in the output is part of the template and prints either way.

This run used the [binary, spec and proof templates](https://github.com/apenugon/maraca/blob/0ab19c436d3c4fd612fb060fa6873b1e92768fe0/src/main.rs#L1346-L1394)
with a [starter manifest](https://github.com/apenugon/maraca/blob/0ab19c436d3c4fd612fb060fa6873b1e92768fe0/src/manifest.rs#L778-L815)
assembled locally. The adapter handles standalone binary starters with no
dependencies. It uses the installed compiler and skips Maraca's toolchain
selection and lockfile. We did not run the Maraca CLI or compare Linux output.
[Maraca's Mac driver](https://github.com/apenugon/maraca/blob/0ab19c436d3c4fd612fb060fa6873b1e92768fe0/src/native.rs#L226-L239)
looks for `build/native/rattle` and `mirc`. [Discussion 19](https://github.com/apenugon/maraca/discussions/19)
tracks the work on using the same project with both compilers.

## Run the overflow test

Use an Apple Silicon Mac with macOS 26 or newer, Xcode Command Line Tools,
Python 3, curl and the [Rattle kit](../../macos/package/dev/README.md).
From this checkout, run

```sh
bash community/maraca/run-seed.sh "$(brew --prefix rattle-arm64)/libexec"
```

With a standalone kit, pass the directory containing `bin` and `lib` instead.
The script downloads only the pinned Maraca source file, checks its SHA-256
and builds both variants in a temporary directory. It leaves the kit alone.

```text
main.rs: OK
seed 33c66eece1f91a72 hello_rattle::test_checked_add exited 50 (expected 50)
control 33c66eece1f91a72 hello_rattle::test_checked_add exited 132 (expected 132)
```

The [test protocol](../../rattle/bazel/run_tests.sh) uses 50 for a normal
return and 132 for a panic (SIGILL). The script succeeds only if both match.

## What ran

The script renders Maraca’s binary template as `hello_rattle` and adds
`aarch64-linux` to its target list. The original lists only `x86_64-linux`.
The hosted compiler discovers the real `#[test]` and the bootstrap compiler
builds it with Rattle’s [plain harness](../../rattle/bazel/harness/plain.rt).
The [native linker](../../macos/native/build.sh) turns the image into a Mac
executable. The run skips proofs and does not invoke `maraca shake`.

Both runs used an M2 Max on macOS 27.3. The same test ID and statuses
came back with the [staged 0.4.0 compilers and libraries](https://github.com/parasxos/rattle-arm64/tree/0e874ef3f41faa1faed661222d1152e8e46a52d5)
and the [0.3.2 compiler pair](https://github.com/parasxos/homebrew-tap/blob/55e302817a3a8762357e494ecd69644a9291fef6/Formula/rattle-arm64.rb)
from source `7114c55084afe0d55b4663c2658c347ab14217e5`. Both used the harness
and linker from [5543430c9](https://github.com/parasxos/rattle-arm64/tree/5543430c9a63f867156b78238e620887442085f1).
The [script](run-seed.sh) pins Maraca at `ad70537ad38947726a5d8cc9ec9b6124e18264c8`.
