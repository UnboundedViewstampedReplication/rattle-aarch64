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

## Compatibility check

The [macOS 15.8.3 job](https://github.com/parasxos/rattle-arm64/actions/runs/52101189010/job/161109340295)
identified its CPU as Apple M1 (Virtual). The step named “Check host and
verify the compiler before use” verified the archive and installed compiler
hashes above, ran the runtime probe, and compiled and ran both examples.
This step passed. Separate Homebrew and package tests failed in that job.

An Apple M2 Max running macOS 27.3 used the same compiler and archive,
including both examples, in two fresh installations. The Mach-O load
command specifies a minimum system of 15.0. No other chip models were
measured here. With the downloaded archive, Xcode tools, rustc and Darwin
LLD available, repeat the local check from the source checkout.

```sh
RATTLE_PREVIEW="$archive" RATTLE_LINKER=lld python3 -B macos/checks/preview.py -v
```

Set `archive` to the downloaded file's full path. The preview test also
checks an incorrect digest, all 21 library files, the signed output of
both installs and clean versus incremental builds. Check for an actual
test pass. Missing prerequisites produce a skip.

## Homebrew formula check

The [public tap](https://github.com/parasxos/homebrew-tap) installed the baseline
preview with one command on a clean macOS 26.7.3 runner. The [install job](https://github.com/parasxos/rattle-arm64/actions/runs/52109566558/job/161129162004)
resolved both aliases, built and ran a single source file and a project,
then removed the formula. The tap may now serve a newer version.
Use the archive above for exactly 0.1.1.

```sh
brew install parasxos/tap/rattle-arm64
brew test parasxos/tap/rattle-arm64
```

### Earlier disposable tap checks

The [ordinary Homebrew lifecycle step](https://github.com/parasxos/rattle-arm64/actions/runs/52104016943/job/161122785677)
installed version 0.1.0, ran `brew test`, upgraded to 0.1.1, ran the tests
again and uninstalled both versions. Each test compiled and ran the two
examples. The tap used one pinned package with two formula versions to
exercise version selection. No public tap or automatic upgrade is implied.
A separate step for the local bottle failed in that run.
