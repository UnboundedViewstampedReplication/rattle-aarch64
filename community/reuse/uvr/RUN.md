# UVR on ARM64 Linux, 30 December 2026

One local run of [compare.sh](compare.sh) and one repeat for each revision.
Both used the same cached compiler matching the
[Preview 3](https://github.com/parasxos/rattle-arm64/releases/tag/v0.1.0-arm64-preview.3)
digest. UVR's own gitlink still points at Preview 1.

| UVR commit | First call | Same command again | Comparisons | Rattle tests |
| --- | ---: | ---: | ---: | ---: |
| [9858967](https://github.com/UnboundedViewstampedReplication/uvr-core/commit/98589671d5661ccb28b065bcd847b5954f8e9209) | 6.734 s | 0.114 s | 8/8 | 17/17 |
| [bc4a19a](https://github.com/UnboundedViewstampedReplication/uvr-core/commit/bc4a19a4625fec41d90e47ee6267e62730a24bd3) | 6.855 s | 0.115 s | 8/8 | 17/17 |

Wall time from Bash `time` on Ubuntu 24.04.5 AArch64 in Docker on an M2 Max,
4 KiB pages, Rust 1.96.0, GCC 13, Python 3.12. Cargo ran offline.
The first call included the compiler digest check, seven standard library
crates, both application libraries and both Python suites. Replay included
copying and checking the local pair and running both suites. Neither time
includes a compiler bootstrap, download, proof or VM startup.

## What went wrong

On `bc4a19a`, the original driver failed seven comparisons before any
adaptation. [The client format changed](https://github.com/UnboundedViewstampedReplication/uvr-core/commit/27190398df9e8d3aa94319674e89d4f8a11c4374).
The standalone tests had already moved to it.

| C ABI | Earlier driver | Adapted driver |
| --- | --- | --- |
| Genesis | Three arguments | Four, including the local node |
| Member | Node and weight | System, node and weight |
| Accept | 32 bytes | 40 bytes including the operation ID and payload |
| Entry reply | 24 bytes | 32 bytes, reading payload at offset 24 |
| Commit | Seven declared argument types | Nine, including both slice lengths |

The [driver patch](client-abi.patch) keeps the opaque operation ID constant
and maps the old one word value to the payload in accepts, transferred entries
and votes. A conflict changes the payload alone. Members get distinct system
IDs, including the case with a repeated node. This compares protocol behaviour
across the two implementations. It does not claim that their wire bytes match.

The eight scenarios and the Rust driver are byte identical before and after the
patch. We also applied the patch to an isolated local UVR commit and ran both
suites directly on its committed driver. All 25 tests passed without the
temporary adaptation. Neither source repository in the original comparison changed.

## Reproduce the checks

Use the [setup instructions](README.md) with `app` at one of the two commits.
For a fresh pair in a named directory, run the following from the port checkout.

```sh
tools="$PWD/community/reuse/uvr"
python3 -IB "$tools/test-driver.py" "$app"
pair="$(mktemp -d)/pair"
bash "$tools/compare.sh" --preview3 "$app" "$cache" "$pair"
bash "$tools/replay.sh" --preview3 "$app" "$pair"
bash "$tools/test-pair.sh" "$app" "$pair"
```

The negative checks rejected an altered Rust library, a wrong UVR commit
and a wrong compiler digest before Python loaded either library. A real pair
from the other revision was also refused.

The workflow template passed actionlint. We tested the download command with
a simulated GitHub response and the real files. A wrong run revision and a
mismatched pair were both rejected. We did not run hosted Actions, native Lima,
the Preview 1 compiler, a full bootstrap or the proof job. These are local
development runs by the port maintainers.

## Recorded library digests

From the timed calls above. Rebuilds can differ with build paths and toolchains.
Use the manifest from your own trusted build for replay.

```text
98589671d5661ccb28b065bcd847b5954f8e9209
bc007a6afd5338e74629a4c40ccb95cea68790f9c688295fe87d5322761c626c  libuvr.so
42b8dfe2990772749b2d8b2299fd02d4b2cf8d99e0368369e0240e1024263417  uvr_core_lib

bc4a19a4625fec41d90e47ee6267e62730a24bd3
4dd3d704fddbebb9dd15e6b5f33d3adf981f64c21255738db1d4dd0463729943  libuvr.so
7347bd10febb9d11ec3ffb02ea5a015d8587de32c9ec7ebb0e4d8c1657609765  uvr_core_lib
```
