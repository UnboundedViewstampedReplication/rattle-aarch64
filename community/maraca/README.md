# Run a Maraca test on Apple Silicon

What happens when you add one to the largest signed 64 bit integer?
The [Maraca](https://github.com/apenugon/maraca) starter expects `None`.
On Apple Silicon with macOS 26 or newer, Homebrew, the Xcode Command Line
Tools and Maraca installed, try it in a new directory.

```sh
brew install parasxos/tap/rattle-arm64
maraca new hello_rattle --bin
cd hello_rattle
rattle-mac test
```

```text
ok      hello_rattle::test_checked_add
1 passed, 0 failed, 0 ignored
```

Already have Rattle? Run `brew upgrade parasxos/tap/rattle-arm64` if you
have an older version. [0.4.2](https://github.com/parasxos/rattle-arm64/releases/tag/v0.4.2)
includes the test runner. Tests run without proof checking.

## Try a pinned kit on your own starter

Keep your current compiler selected. From the root of [this checkout](https://github.com/parasxos/rattle-arm64/tree/49de4cfef67190c4a682cd967d51cac4e65b70ec),
point the last argument at a trusted standalone binary starter. You need
Homebrew Bash, Python 3.13 and 2 GB free. Choose a new folder for the kit.

```sh
python3 -IB community/mac-comparison/try-kit.py "$HOME/Rattle-0.4.2" &&
  "$HOME/Rattle-0.4.2/bin/rattle-mac" test /path/to/hello_rattle
```

The [installer](../mac-comparison/try-kit.py) checks the pinned 0.4.2
downloads and leaves your Homebrew links alone. For the unmodified
`hello_rattle` starter, look for `ok      hello_rattle::test_checked_add`
and `1 passed, 0 failed, 0 ignored`. To test a later revision, repeat
only the second line. Move the private kit folder to the Trash when done.

Sharing a result is optional. [Report a build or the first error](https://github.com/parasxos/rattle-arm64/issues/new?template=build.yml)
with the public starter commit, macOS version and test summary. Leave out
private paths and source. A second commit can go in the same issue.

## Use `rattle-mac test`

From a standalone Maraca binary starter you trust, list the tests or run
just the overflow check.

```sh
rattle-mac test --list
rattle-mac test --filter checked_add
```

## Run both on the same starter

If you already use Maraca’s native Apple Silicon toolchain, keep that
toolchain selected. From the same `hello_rattle` directory run

```sh
maraca shake && rattle-mac test
```

[Maraca 0.1.36](https://github.com/apenugon/maraca/tree/31f54f6a2fa019b13abf0b2255c8a213d66bbcb9)
ran the overflow test with its standard `aarch64-darwin` toolchain 0.1.0.
[Maraca’s registry](https://maraca.dev/api/v1/toolchains) credits
[jiayaoqijia’s port](https://github.com/jiayaoqijia/rattle-arm) for that compiler.
Maraca’s certificate reports partial functional proofs because `main` has no
functional contract. Rattle ARM64 0.4.2 then ran the same test separately
without proofs. It contributes no tests to Maraca’s certificate.

[See the two runs and file hashes](same-starter.txt). All seven original files
were unchanged after each command. Neither command needs a Maraca patch.

For a failure you can reproduce, change only the expected result of
`checked_add(i64::MAX, 1)` from `None` to `Some(0)` in a fresh copy.
Run each command separately so the first failure cannot skip the second.
Both exited 1. Maraca printed `NOT VERIFIED` even though the arithmetic
function still satisfied its contract. The test expected the wrong answer.

## Run the starter in GitHub Actions

Copy [mac-test.yml](mac-test.yml) to `.github/workflows/mac-test.yml` in
a trusted starter project with `maraca.toml` at its root. On pushes to
`main`, an Apple Silicon runner installs the pinned 0.4.2 formula and runs
`rattle-mac test`. A failing test fails the job.

## See a test fail

From the root of a [Rattle ARM64 checkout](https://github.com/parasxos/rattle-arm64),
pass the path to the fresh starter you created above.

```sh
bash community/maraca/run-seed.sh /path/to/hello_rattle
```

The [check](run-seed.sh) runs the original, checks the directory for changes,
then replaces `None` with `Some(0)` in a temporary copy. The same test now
fails with exit code 1.

```text
FAILED  hello_rattle::test_checked_add: panicked
0 passed, 1 failed, 0 ignored
```

## Integrate a test runner

Only run trusted projects. Each selected test runs in its own process.
Use `--list` for discovery. It prints the compiler's ID and name, followed
by `ignored` or `panics` with an optional hex message when applicable.

```text
33c66eece1f91a72 hello_rattle::test_checked_add
```

| Command | What it runs |
| --- | --- |
| `rattle-mac test` | A standalone Maraca binary starter in the current directory. A project path or `maraca.toml` also works. |
| `rattle-mac test file.rt --crate-name sample` | One file with core and std. The default name is `app`. |
| `rattle-mac test app.crates` | The last crate in a [dependency ordered project](../../macos/package/dev/test-example/app.crates). Dependencies build without their tests. |
| `rattle-mac test --filter checked_add` | Names containing this text. An exact ID such as `33c66eece1f91a72` also works. |
| `rattle-mac test --timeout 10` | Up to ten seconds per test. The default is 60. |

Use the exit status for automation. **0** means success, **1** means at least
one test failed or timed out, and **2** means an input, discovery or build
error. An empty list or unmatched filter returns 2. Ignored tests are listed
and skipped. The [harness](../../rattle/bazel/harness/protocol.rt) returns 50
after a successful test. A program that exits with 0 before finishing its test
fails. Tests run without proof checking.

The [Maraca v0.1.35 starter](https://github.com/apenugon/maraca/blob/ad70537ad38947726a5d8cc9ec9b6124e18264c8/src/main.rs#L1346-L1391)
declares only `x86_64-linux`. For that exact first line, the runner adds
`aarch64-linux` in a temporary copy. Direct file and `.crates` inputs keep
their declared targets. The starter adapter uses Python 3.11 or newer and
the installed compiler. It accepts no dependencies or custom build options.
Maraca retains responsibility for toolchain selection, dependency resolution,
lockfiles and proofs. [Discussion 19](https://github.com/apenugon/maraca/discussions/19)
tracks the separate integration with `maraca shake`.

## Add a Mac check after Maraca’s certificate

From a Rattle ARM64 checkout, use the [adapter](shake.sh) on a trusted
standalone binary starter.

```sh
bash community/maraca/shake.sh --also-rattle-mac /path/to/hello_rattle
```

Without the flag the adapter only runs `maraca shake`. It keeps your
selected compiler and passes through Maraca’s output and exit status.
If Maraca succeeds and you opted in, it runs `rattle-mac test --list` and
then `rattle-mac test` in the same directory. These tests are separate
from the certificate. A failed Mac test exits 1. Discovery and build
errors exit 2. This flag belongs to the adapter. No Maraca patch is needed.

To repeat the [recorded comparison](same-starter.txt), use the Maraca
0.1.36 build and native toolchain above with Rattle ARM64 0.4.2.

```sh
python3 -IB community/maraca/check-shake.py
```

The [check](check-shake.py) verifies the seven starter hashes and the
compiler hash on each certificate. It changes the overflow expectation
only in a temporary copy. Maraca rejects that copy, so the adapter stops
and the check runs the Mac test independently to confirm the same failure.

## Check the app separately

From the root of a Rattle ARM64 checkout, run the [app adapter](run-app.py).

```sh
python3 -IB community/maraca/run-app.py /path/to/hello_rattle
```

This checks the program’s intermediate representation (MIR), then builds
and runs the app. The MIR verdict excludes the Mac executable and runtime.
Without cached records the library checks can take an hour. Pass
`--unproved` before the project path to skip proofs. The word `verified`
in the output comes from Maraca’s template.
