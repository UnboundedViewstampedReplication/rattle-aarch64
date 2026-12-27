# Apple Silicon baseline preview 0.1.1

This [snapshot](https://github.com/parasxos/rattle-arm64/tree/af92ad54303c363be074d3575b57505cd54e3c00)
contains a standalone compiler, 21 standard library artifacts, a launcher,
local runtime sources, notices and two examples. It has an ad hoc signature.
It does not include a prover, optimizers or an Apple notarization ticket.
Only run trusted code. Compatibility on different Apple Silicon models and
Homebrew installation are tracked separately in [CI](../../.github/workflows/mac-prebuilt.yml).

Use a native arm64 Python, Xcode command line tools and macOS 15 or later.
On macOS 15 use a stable rustup installation with Darwin LLD.
From a new directory, download the pinned archive and installer.

```sh
url=https://raw.githubusercontent.com/parasxos/rattle-arm64/af92ad54303c363be074d3575b57505cd54e3c00
archive=rattle-arm64-macos15-preview.tar.gz
curl -fLO "$url/install.py"
curl -fLO "$url/$archive"
python3 -IB install.py "$archive" ./rattle-preview --sha256 df18ff3dc0d7f6955b69a3e5575687ed9b8aba30f7956644276fc2d463d22db5
./rattle-preview/bin/rattle-mac --doctor
./rattle-preview/bin/rattle-mac rattle-preview/examples/hello.rt -o ./hello --run
```

The expected output is `Hello from ARM64`. Keep both downloaded files for
offline reinstallation into a new directory. No tap or global install is needed.

## Build inputs

The [compiler sources](https://github.com/parasxos/rattle-arm64/tree/7114c55084afe0d55b4663c2658c347ab14217e5/rattle)
and [generation inputs](../rebuild/SEED.md) yielded the compiler ID
`5b1b23bf28ccfb54`. The stage 1 native compiler SHA256 was
`6df964acbfbaddc5e85d2fae329650af7e485c42900fc29e95f794177b88cf3a`.
It recompiled the 81 bootstrap crates from source on Apple M2 Max.
The Mac assembly from that build was linked with `macos/macho.py` using
Darwin LLD, minimum system 15.0. The installed compiler SHA256 is
`d8d3b99e57d68dfc7e26cb4341884c21485ef5c8a52469bc277e5a31f72e640b`.
It links to libSystem. Its only native library inputs come from this
project's seven library crates. See `inputs.txt`, `SOURCE`, `BUILDINFO.json`
and `SHA256SUMS` inside the package for provenance and individual file hashes.

The earlier [local build report](native-build.json) records the first
stage and its native examples. Its archive used the host OS deployment
target. Its checksum differs from this preview.
