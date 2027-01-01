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

## Build and test a project

[Use the reusable workflow](workflow.md) for a checked build, file
annotations and JUnit results on GitHub or a dedicated Mac.

Use these steps in the macOS 26 job above to build a project from your
own repository. The example pins the action that accepts project inputs.

```yaml
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: parasxos/rattle-arm64/setup-rattle@ffe866d71c112b15ebd5bbf70b2f7ab086423ec4
        id: rattle
        with:
          version: '0.4.2'
          project: app.crates
          proof: checked
          run-tests: 'true'
          add-to-path: 'true'
      - name: Run the program
        env:
          PROGRAM: ${{ steps.rattle.outputs.program }}
        run: '"$PROGRAM"'
```

| Input | Default | Other choices |
| --- | --- | --- |
| `version` | `0.4.2` | [0.4.1](https://github.com/parasxos/homebrew-tap/blob/4e67040971a326c1611e0be476a2607f33e5ef61/Formula/rattle-arm64.rb) for builds only. Each version has a pinned tap revision and formula digest. |
| `project` | Bundle's hello | A trusted `.rt` or `.crates` file relative to the workspace or an absolute path. The action builds your program and leaves running it to you. |
| `proof` | `checked` | `unproved` skips proof checking. A checked build fails if it lacks the MIR verdict. |
| `run-tests` | `false` | `true` runs `rattle-mac test` on your project after the build. Tests execute code without checking proofs, even following a checked build. |
| `add-to-path` | `false` | `true` adds this installation's `bin` to PATH for subsequent steps in the job. |

The `program` and optional `test-log` outputs are file paths inside the
runner's temporary directory. They last for the job. A failed build or
test fails the action. An Actions job waiting for a Mac has no build
result until a runner starts it.

On 1 January 2027 the action's shell step ran in a new local Git
repository on macOS 27.3 using the installed 0.4.2 package. We copied the
[two-crate project](../macos/package/dev/test-example) into the repository.
The checked build reported a program MIR verdict and printed `25` when run.
The separate test passed `app::sum_of_squares`. We also ran the workflow's
PATH, executable and test log checks with `proof: unproved`. This reused
an existing Mac installation. A clean hosted install is a separate check.
A [second trial](records/project-0.4.2.txt) installed the kit in a private
Homebrew prefix and repeated the checked build and test.

For repeated builds see [the optional proof cache](CACHE.md). It requires
a newer action pin than the example above. Sharing is off by default.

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
