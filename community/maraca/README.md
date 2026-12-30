# Does Maraca’s overflow test run on Apple Silicon?

Yes. [Maraca’s starter project](https://github.com/apenugon/maraca/blob/ad70537ad38947726a5d8cc9ec9b6124e18264c8/src/main.rs#L1348)
expects `checked_add(i64::MAX, 1)` to return `None`. Change that expectation
to `Some(0)` and the same test panics.

## Try it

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
