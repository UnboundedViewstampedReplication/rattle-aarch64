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
