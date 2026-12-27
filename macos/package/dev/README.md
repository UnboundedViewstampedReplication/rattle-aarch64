# Rattle for Apple Silicon

Use an Apple Silicon Mac with macOS Tahoe 26 or newer, Homebrew and
the Xcode Command Line Tools. Homebrew supplies Bash and Python.

```sh
brew install parasxos/tap/rattle-arm64
rattle-mac "$(brew --prefix rattle-arm64)/libexec/examples/hello.rt" -o ./hello --run
```

For an existing installation, use `brew upgrade parasxos/tap/rattle-arm64`.
The aliases in this tap are `rattle` and `rattle-macos`. Prefer the full
name when several taps provide Rattle. Run `brew test parasxos/tap/rattle-arm64`
to try the examples or `brew uninstall parasxos/tap/rattle-arm64` to remove it.

The [0.2.0 base archive](https://github.com/parasxos/rattle-arm64/tree/413d91d2cd668ee17446b78d2d7be0aca1e7ccfa)
contains a bootstrap compiler, its 21 library files and a
[native single-file linker](../../native/README.md). A normal
`rattle-mac file.rt -o app` build needs neither Python nor external linking
tools. Use a .crates manifest for projects. Project builds use Python
and the Apple toolchain. All native code is experimental and unproved.
Use trusted code only. The binaries are ad hoc signed, without notarization.

[Start a live app and click through to source](live/README.md) with
`rattle-live` and `rattle-trace`. Saving a file may execute it.
For interactive operation you need a logged-in desktop session.

## Build the base archive

Use [the bootstrap procedure](../../rebuild/SEED.md) with
`RATTLE_MACOS_MIN=26.0`, `RATTLE_LINKER=lld` and
`MACOSX_DEPLOYMENT_TARGET=26.0`. Use a matching prefix and handoff.
From the repository root, prepare a new archive and test a relocated copy.

```sh
python3 -B macos/package/dev/bundle.py "$prefix" "$handoff" kit.tar.gz
mkdir unpacked
tar -xzf kit.tar.gz -C unpacked
(cd unpacked/rattle && shasum -a 256 -c SHA256SUMS)
python3 -IB macos/package/dev/live/smoke.py "$PWD/unpacked/rattle"
```

The [public formula](https://github.com/parasxos/homebrew-tap/blob/main/Formula/rattle-arm64.rb)
pins each archive by commit and SHA256. The installation checks the inner
manifest before running the tools.
