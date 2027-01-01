# Compare two Mac kits on the same project

Use the [frozen inputs](pins.json) for Rattle ARM64 0.4.2 and Rattle MPE
2026.12.30. Both ports provide a command called `rattle-mac`. Select the
two absolute paths explicitly and use a separate work directory for each.
The peer is never needed to build or run our compiler.

```sh
python3 -B freeze.py --new results.json
```

This checks all input hashes and writes a blank comparison. With local
copies of the two pinned Homebrew formulas, add
`--formulas path/to/rattle-arm64.rb path/to/rattle-macos.rb` to check
those hashes as well. Each formula identifies its own package resources.

Use a copy of the fixtures for each run. Keep both kits on the same Mac,
SDK and architecture. Record a different host as a new comparison.
Try each default first. Then ask for a proof explicitly where supported.
For the false contract use the manifest and require a diagnostic about
that contract. A failed install, parse error or missing SDK cannot pass it.
Use the live event list with each kit's own starter, since their state
formats differ. Compare the observed states, not the template syntax.

Record stdout, stderr, status, generator and proof scope. Mark a missing
capability `unsupported`. A supported mode deliberately left out is
`skipped`. Give the reason in either case. Leave an unattempted row
`not_run`. Do not time a failed run as a speed result.

See the [independent choice protocol](cohort.md). This directory defines
the comparison. It contains no claim of an outside trial or a faster kit.

## Try 0.4.2 without changing your current rattle-mac

Use a native Apple Silicon shell on macOS 26 or newer with the Xcode
Command Line Tools, Homebrew, its Bash and Python 3.13 installed. From
this directory, with MPE already on your PATH, run the following.

```sh
MPE="$(command -v rattle-mac)"
trial="$(mktemp -d)"
python3 -IB try-kit.py "$trial/Rattle 0.4.2"
OUR="$trial/Rattle 0.4.2/bin/rattle-mac"
python3 -B compare.py --ours "$OUR" --mpe "$MPE"
"$MPE" --help
```

The installer reads the pinned Homebrew formula as data. It verifies
the formula, downloads and inventories, checks the binary signatures and
installs the proof records. It uses matching downloads from the Homebrew
cache when available. Budget 2 GB of free space. It refuses to overwrite a
destination and never adds a tap, changes PATH in the caller or links a keg.
Remove the private installation by moving the new Rattle 0.4.2 folder
to the Trash. Keep any existing Homebrew installation.

[Preview your own project](import.md) or [read the comparison](comparison.md).

[Try both kits in your assigned order](choice.md) and keep the result locally.
