# Run a Maraca test on Apple Silicon

The Maraca starter checks what happens when you add one to the largest signed
64 bit integer. With [Maraca](https://github.com/apenugon/maraca) installed on
Apple Silicon and macOS 26 or newer, run these commands in a new directory.

```sh
brew install parasxos/tap/rattle-mac-test
maraca new hello_rattle --bin
cd hello_rattle
rattle-mac-test
```

```text
ok      hello_rattle::test_checked_add
1 passed, 0 failed, 0 ignored
```

The [Homebrew add-on](https://github.com/parasxos/homebrew-tap/blob/29a9f9f0bff2dd25d2529ec96d52e16d090d93ec/Formula/rattle-mac-test.rb)
installs the compiler if needed. It leaves the 0.4.1 launcher alone.
Tests run without proof checking. [Report a build or the first error](https://github.com/parasxos/rattle-arm64/issues/new?template=build.yml).

## Use `rattle-mac test`

For a tool that invokes `rattle-mac test`, put the add-on first in the
current shell. Ordinary builds still use the installed compiler.

```sh
export PATH="$(brew --prefix rattle-mac-test)/libexec/bin:$PATH"
rattle-mac test --list
rattle-mac test
```

## Run the starter in GitHub Actions

Copy [mac-test.yml](mac-test.yml) to `.github/workflows/mac-test.yml` in
a trusted starter project with `maraca.toml` at its root. The example runs
on pushes to `main` on a fresh Apple Silicon runner, pins both formulas
to the same tap commit and returns the exit status of `rattle-mac-test`.
It runs the tests without checking proofs.

## Try it from a source checkout

To try the launcher from this repository with the [0.4.1 kit](../../macos/package/dev/README.md)
without installing the add-on, start at the root of `rattle-arm64`.

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
here="$PWD"
work="$(mktemp -d)"
"$kit/tools/python3" -IB macos/package/dev/preview-tests.py "$kit" "$work/preview"
export PATH="$work/preview/bin:$kit/tools:$PATH"
cd "$work"
maraca new hello_rattle --bin
cd hello_rattle
rattle-mac test --list
rattle-mac test
```

The [preview](../../macos/package/dev/preview-tests.py) reuses the installed
compilers, libraries and linker. It leaves Homebrew untouched. Open a new
terminal to go back to your usual command. With a kit that already lists
`rattle-mac test` in its help, skip the preview setup.

To see a real failure, run this from the same shell.

```sh
bash "$here/community/maraca/run-seed.sh" "$PWD"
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

## Proposed hook for `maraca shake`

[Maraca at 708f0fb](https://github.com/apenugon/maraca/blob/708f0fb1f6f872e88032d44731f0019d542387f1/src/native.rs#L2502-L2519)
has no external runner setting. Keep Maraca's compiler selection, build and
proof checks. After they pass, offer an explicit opt-in at the call to
`run_native_tests`. Keep the native runner as the default.

For the Mac runner, record the compiler version separately and restrict
the option to a supported standalone starter.
Run `rattle-mac-test --list` from the project root. If it succeeds, run
`rattle-mac-test` there. Pass arguments directly without a shell.
Preserve the output and distinguish test failures (1) from runner errors (2).

## Check the app separately

```sh
python3 -IB "$here/community/maraca/run-app.py" "$PWD"
```

The [app adapter](run-app.py) builds and runs the program. With the 0.4.1 kit
it checked the program's intermediate representation (MIR), reused seven
library proof records and printed `hello from hello_rattle — verified checked_add(2, 3) = 5`.
The verdict excludes the Mac executable and runtime. Without cached records
the library checks can take an hour. Pass `--unproved` before the project
path to skip proofs. The word `verified` in the output comes from the template.
