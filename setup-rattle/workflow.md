# Check your project in GitHub Actions

Commit this as `.github/workflows/mac.yml` in your own repository.
Set the project path to a trusted executable `.crates` file or a single
`.rt` file with tests. The default runner is GitHub's `macos-26`.

```yaml
name: Check Rattle on Mac
on:
  push:
    branches: [main]
  workflow_dispatch:
permissions:
  contents: read
jobs:
  mac:
    uses: parasxos/rattle-arm64/.github/workflows/rattle-mac-project.yml@e4ab1047da0d9d4f0101dbecdf2b5b90172db94d
    with:
      project: app.crates
```

The [workflow](../.github/workflows/rattle-mac-project.yml) pins the setup
action, Homebrew 0.4.2 and the [reporter](report.py). It checks the bundled
hello program before running two independent commands on your project.

```sh
rattle-mac ./app.crates --prove -o "$(mktemp -d)/app"
rattle-mac test ./app.crates
```

A checked build gives a verdict on program MIR. It does not prove a running
Mac executable. The separate test program runs without proofs and tests
the last crate in the manifest. A failed phase or no active tests fails
the job. Open the file annotation for the local command. Diagnostics use
the compiler's file and line where available. Failed tests point to a
unique declaration in the matching crate root. If no line can be identified,
the annotation points to the project file.

Download `rattle-mac-junit` from the run summary for the checked build and
individual tests. GitHub keeps it for seven days. A job that never gets a
runner or stops during installation produces no project test results.

## Use a dedicated Mac when hosted jobs cannot start

Register a dedicated Apple Silicon runner with labels `self-hosted`, `macOS`,
`ARM64` and `rattle-mac`. Use macOS 26 or newer, Homebrew and Xcode Command
Line Tools. Start from a clean runner with no competing tap or kit. Restrict
the runner group to trusted repositories and workflows. Add
`self_hosted: true` beside `project` under `with` and dispatch the workflow
on your protected default branch. The opt-in accepts only pushes and
manual runs on that branch. Other events fail on a hosted machine before
checkout. Never use a persistent Mac for untrusted code.

Run `python3 -B setup-rattle/test_report.py` from this repository to check
the reporter offline. The replay tests cover diagnostics and JUnit output.
A GitHub runner is needed to exercise scheduling and artifact upload.
