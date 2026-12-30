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
