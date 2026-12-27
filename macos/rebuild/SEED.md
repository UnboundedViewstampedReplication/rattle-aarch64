# Bootstrap directly on Apple Silicon

Use a clean checkout, a **trusted** arm64 Mac Rattle CLI and the three source
crates from [the generated source bundle](REGENERATE.md). A builder that
already has a native baseline compiler can use it directly. For a previous
hosted ARM64 release, see [the stage 0 bridge](../hosted/ARCHIVE.md).
These are separate entry points. The resulting baseline compiler contains
no Rust proof engine, proof claims, optimized backend or Linux host.

From the checkout, using Python 3.11+, Xcode command line tools and a
supported [linker](../README.md), choose a new output directory. Set
CLI_SHA256 and MANIFEST_SHA256 to the trusted compiler digest and the
digest of the bundle's SHA256SUMS file. The compiler runs with your user
permissions. A checksum alone cannot establish that an input is safe.

```sh
python3 -B macos/rebuild/seed.py "$CLI" "$BUNDLE" "$OUT" \
  --cli-sha256 "$CLI_SHA256" --manifest-sha256 "$MANIFEST_SHA256"
python3 -B macos/checks/developer.py "$OUT/prefix"
python3 -B macos/package/lifecycle.py "$OUT/prefix" "$OUT/handoff"
```

Add both of the following options only when applicable.

* `--legacy-writer` is for a trusted compiler predating the Mac target.
  It builds the checkout's assembly writer with rustc and converts the
  initial ARM64 link as data. All later links use the Mac target directly.
* `--refresh-source-id` allows a new source ID in a private copy. First
  review changes since the bundle's SOURCE and regenerate the bundle if
  any listing, logic hash or generation input changed. The new ID is
  computed from the actual compiler graph. The original bundle is untouched.

The first pass builds 81 crates. Its compiler then rebuilds all 81 crates,
including the 21 library files, with the new code generator and ID. The transfer directory includes source manifests,
license notices, the exact assembly and a native hello control. The original
Linux bootstrap workflow is independent. Use [the native comparison](README.md)
with this pair of directories to check that subsequent passes agree.

## Local verification

[Native build record](../package/native-build.json) covers the compiler,
generation inputs and both installed examples. The native run used the
[generated inputs](https://github.com/parasxos/rattle-arm64/actions/runs/52089214322)
at 770aa00d and the compiler source at 70e4121b. Between those revisions,
only the Mac assembly writer changed in the compiler's .rt sources. The
original ID 469e9aacd59f1322 was reproduced first and the new sources gave
5b1b23bf28ccfb54. Both options above were required. The initial local host
used a compatible AnTT static library built offline with Rust 1.100.1,
21 locked registry packages, and the project's generated Rust bindings.
Stable Rust omitted the nightly path trimming settings. No archived
compiler or private build tree is included.

The archive digest identifies a local test build. Users need their own
trusted seed or the from-source Linux build. The installer's integrity
checks do not imply Apple notarization or a public release.

## Native reproduction on macOS 27.3

The [consecutive stage report](generations.json) records the verified
digests. The stage 1 compiler built stage 2, which built stage 3 from the
same sources. The first generation changed after rebuilding with the new
ARM64 backend. Stages 2 and 3 matched byte for byte across 81 interfaces,
81 code generation interfaces, 81 objects, the assembly and both entire
signed compiler files. Both built and ran hello, and the two signed hello
executables also matched. These tests used the Apple linker at the host
deployment target. The separately linked macOS 15 archive uses LLD.

Run the commands below to repeat the stage comparison with your own trusted
bootstrap. Use the same linker, SDK and deployment target throughout. The
test compares the first rebuild to the prefix before comparing the second.

```sh
python3 -B macos/rebuild/native.py "$OUT/prefix" "$OUT/handoff" "$OUT/verified" --keep-first
```
