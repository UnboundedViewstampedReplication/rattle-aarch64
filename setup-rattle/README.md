# Set up Rattle on Apple Silicon

Use a macOS 26 or newer Apple Silicon runner with Homebrew and the Xcode
Command Line Tools. The action checks the MIR of the bundled `hello.rt`, compiles and runs it,
then checks for `Hello from ARM64`. No source checkout is needed for this example.

Save as `.github/workflows/hello.yml` and run it from the Actions tab.

```yaml
name: Rattle hello
on: [workflow_dispatch]
jobs:
  hello:
    runs-on: macos-26
    permissions:
      contents: read
    steps:
      - uses: parasxos/rattle-arm64/setup-rattle@6fdb62f922d58daf406c931a24e6c44d77ebf4bb
        id: rattle
      - name: Compile the example project
        env:
          PREFIX: ${{ steps.rattle.outputs.prefix }}
          KIT: ${{ steps.rattle.outputs.kit }}
        run: '"$PREFIX/bin/rattle-mac" "$KIT/examples/hello.crates" -o "$RUNNER_TEMP/project" --run'
```

The `prefix` output contains `bin/rattle` and `bin/rattle-mac`. The `kit`
output points to `libexec`. The `version` output is the package version.

The action installs [0.4.0](https://github.com/parasxos/homebrew-tap/blob/cd779b700763caf315136c84436eb6e793a710da/Formula/rattle-arm64.rb)
with `brew install --skip-link` and leaves `PATH` alone. Homebrew supplies
Bash and Python. A matching installation is reused. If a different version
or an incompatible tap is present, use a fresh runner. The action leaves
the installation and tap on the runner.

Use trusted code only. The [Mac toolchain](../macos/package/dev/README.md)
is experimental. The verdict checks the program’s intermediate representation
(MIR). It does not cover the executable or the Mac runtime.
The [workflow](../.github/workflows/setup-rattle.yml) checks the compiler
digest and rejects an altered copy.

## Local check of 0.4.0

On 30 December 2026, we ran the same two examples on an M2 Max with
macOS 27.3. We staged the [package](https://github.com/parasxos/rattle-arm64/tree/0e874ef3f41faa1faed661222d1152e8e46a52d5)
and installed the release’s [proof records](https://github.com/parasxos/rattle-arm64/releases/tag/v0.4.0)
in a temporary copy. This check covers the local kit. The
[macOS 26 workflow](https://github.com/parasxos/rattle-arm64/actions/runs/52716911277)
tests installation on a hosted runner.

| Input | Program verdict | Observed output |
| --- | --- | --- |
| [hello.rt](records/hello-rt.txt) | MIR checked | Hello from ARM64 |
| [hello.crates](records/hello-crates.txt) | MIR checked | Hello from ARM64 |

Both logs list the excluded modules and seven reused library records.
For each build, we checked the verdict line before running the program.
Appending one byte to a disposable copy of the hosted compiler made the
digest check fail. The installed compiler stayed unchanged.

To compare a local installation with those inputs, run this inside its
`libexec` directory.

```sh
shasum -a 256 -c <<'CHECKSUMS'
492d8228f967c7525dec40dffd8af679f983e72b2862b38fa0c4ec3e2331b97b  bin/rattle-host
2e20a3e6a2aeadd7e5e56c46564926ed122d1180cd8b3f802d3906e27924e664  examples/hello.rt
a1f988451bc5d0b2705923ed5cbbb5e021a9d9ae3cb50dc0ee5f63615f31d862  examples/hello.crates
CHECKSUMS
```
