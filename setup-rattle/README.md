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
      - uses: parasxos/rattle-arm64/setup-rattle@3a4376408e886a56e1c2a1c802042c3772c49455
        id: rattle
      - name: Compile the example project
        env:
          PREFIX: ${{ steps.rattle.outputs.prefix }}
          KIT: ${{ steps.rattle.outputs.kit }}
        run: '"$PREFIX/bin/rattle-mac" "$KIT/examples/hello.crates" -o "$RUNNER_TEMP/project" --run'
```

The `prefix` output contains `bin/rattle` and `bin/rattle-mac`. The `kit`
output points to `libexec`. The `version` output is the package version.

The action installs [0.4.2](https://github.com/parasxos/homebrew-tap/blob/0e910d7d09197437dfda7b296394e79f55ab779c/Formula/rattle-arm64.rb)
with `brew install --skip-link` and leaves `PATH` alone. Homebrew supplies
Bash and Python. A matching installation is reused. If a different version
or an incompatible tap is present, use a fresh runner. The action leaves
the installation and tap on the runner.

Use trusted code only. The [Mac toolchain](../macos/package/dev/README.md)
is experimental. The verdict checks the program’s intermediate representation
(MIR). It does not cover the executable or the Mac runtime.
The [workflow](../.github/workflows/setup-rattle.yml) checks the compiler
digest and rejects an altered copy.

## Checking 0.4.2

On 31 December 2026, we ran the action’s shell commands and the workflow’s
two checks on an M2 Max with macOS 27.3. The action reused the installed
[Homebrew package](https://github.com/parasxos/rattle-arm64/tree/e6af3f25c846ddf4e9f119f27f555d14c67e5c03).
Both outputs matched the linked records. The separate [Homebrew upgrade job](https://github.com/parasxos/rattle-arm64/actions/runs/53023321959)
covers installation and upgrade from 0.4.1.

| Input | Program verdict | Observed output |
| --- | --- | --- |
| [hello.rt](records/hello-rt.txt) | MIR checked | Hello from ARM64 |
| [hello.crates](records/hello-crates.txt) | MIR checked | Hello from ARM64 |

Both builds rejected incompatible cache entries, then reused all seven
packaged library records. The logs list the excluded modules.
For each build, we checked the verdict line before running the program.
Appending one byte to a disposable copy of the hosted compiler made the
digest check fail. The installed compiler stayed unchanged.

To compare a local installation with those inputs, run this inside its
`libexec` directory.

```sh
shasum -a 256 -c <<'CHECKSUMS'
6021289df967dd6fa3c72d20e9d9232014cf8805835367e63a300f18463784d8  bin/rattle-host
2e20a3e6a2aeadd7e5e56c46564926ed122d1180cd8b3f802d3906e27924e664  examples/hello.rt
a1f988451bc5d0b2705923ed5cbbb5e021a9d9ae3cb50dc0ee5f63615f31d862  examples/hello.crates
CHECKSUMS
```
