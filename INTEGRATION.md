# Main branch and archived builds

Both teams integrate directly on `main`. Use a fresh clone for a new build.
Keep local work on its current checkout until it is committed or backed up.
If your remote is the public fork, you can get a separate working tree
without resetting or stashing any local edits.

```sh
git clone --branch main https://github.com/parasxos/rattle-arm64.git rattle-main
cd rattle-main
python3 -B check-arm64.py
python3 -B macos/status.py --open
```

Bring selected local changes over from the original checkout, run the
relevant tests and push to `origin main`. If another contributor has pushed,
fetch and reconcile their changes first. Keep other repositories and
experimental worktrees separate. A local checkout of the upstream release
can have a different `origin`.

## What runs from main

* The Mac runtime, compiler, package and proof workflows use the main
  branch. The native compiler job accepts handoffs only from this
  repository's bootstrap on main.
* [Hardware replay](.github/workflows/github-hardware.yml) records 35
  cases twice on ARM64 Linux. The local sample and recorder reproduce the
  [original inputs](https://github.com/parasxos/rattle-arm64/actions/runs/51326237169).
  [The Lean replay](https://github.com/openrattleorg/rattle/pull/1400)
  and [the comparison recipe](https://github.com/openrattleorg/rattle/pull/1547)
  were merged upstream. Their upstream histories remain separate.
* [The WebAssembly workflow](.github/workflows/wasm.yml) tests the demo
  and publishes the [listed site files](macos/web/public.txt) from
  `macos/web`, including the captioned movie. Deployment requires the main branch and the `github-pages`
  environment. It checks the public files against the checkout.

## Reproducing earlier builds

[Archive tags](https://github.com/parasxos/rattle-arm64/tags) under
`archive/2026-12-27/` preserve the old branch tips. The Rattle runtime
verification branch pointed to the same commit as the ARM64 integration
branch. Both are preserved at `archive/2026-12-27/arm64`.

The [Homebrew formula](https://github.com/parasxos/homebrew-tap/blob/main/Formula/rattle-arm64.rb)
pins package files by commit and checksum. The following archives remain
available independently of the current source checkout.

| Package | Archive tag suffix | Original package tree |
|---|---|---|
| Baseline | `preview/macos-arm64-0.1.1` | [af92ad54](https://github.com/parasxos/rattle-arm64/tree/af92ad54303c363be074d3575b57505cd54e3c00) |
| Tahoe base and live tools | `preview/macos-arm64-0.2.0` | [413d91d2](https://github.com/parasxos/rattle-arm64/tree/413d91d2cd668ee17446b78d2d7be0aca1e7ccfa) |
| Hosted compiler and libraries | `preview/macos-arm64-0.3.0` | [394e513e](https://github.com/parasxos/rattle-arm64/tree/394e513e02d7b049615cc5d08c476687fab1ae51) |
