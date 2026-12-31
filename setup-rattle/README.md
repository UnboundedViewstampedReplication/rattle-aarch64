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
      - uses: parasxos/rattle-arm64/setup-rattle@fcf34ae725862c24854d8ec249a95b7a66ba57cb
        id: rattle
      - name: Compile the example project
        env:
          PREFIX: ${{ steps.rattle.outputs.prefix }}
          KIT: ${{ steps.rattle.outputs.kit }}
        run: '"$PREFIX/bin/rattle-mac" "$KIT/examples/hello.crates" -o "$RUNNER_TEMP/project" --run'
```

The `prefix` output contains `bin/rattle` and `bin/rattle-mac`. The `kit`
output points to `libexec`. The `version` output is the package version.

The action installs [0.4.1](https://github.com/parasxos/homebrew-tap/blob/4e67040971a326c1611e0be476a2607f33e5ef61/Formula/rattle-arm64.rb)
with `brew install --skip-link` and leaves `PATH` alone. Homebrew supplies
Bash and Python. A matching installation is reused. If a different version
or an incompatible tap is present, use a fresh runner. The action leaves
the installation and tap on the runner.

Use trusted code only. The [Mac toolchain](../macos/package/dev/README.md)
is experimental. The verdict checks the program’s intermediate representation
(MIR). It does not cover the executable or the Mac runtime.
The [workflow](../.github/workflows/setup-rattle.yml) checks the compiler
digest and rejects an altered copy.

## Checking 0.4.1

On 31 December 2026, we ran the action’s shell commands and the workflow’s
two checks on an M2 Max with macOS 27.3. The action reused the Homebrew
[package](https://github.com/parasxos/rattle-arm64/tree/8c164f5f131ac1e30a01f71ec8bc34d6f4a13fd6)
already installed on the Mac. A separate [macOS 26 run](https://github.com/parasxos/rattle-arm64/actions/runs/52887238669)
installed 0.4.0, upgraded to [0.4.1](https://github.com/parasxos/rattle-arm64/releases/tag/v0.4.1)
and checked a build using the installed proof records.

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
aa2572327966eed16bc3017d73c783e21d249483008ec280c6d6ba24f9444eac  bin/rattle-host
2e20a3e6a2aeadd7e5e56c46564926ed122d1180cd8b3f802d3906e27924e664  examples/hello.rt
a1f988451bc5d0b2705923ed5cbbb5e021a9d9ae3cb50dc0ee5f63615f31d862  examples/hello.crates
CHECKSUMS
```
