# Linux and Apple Silicon

| I want to | Start here |
| --- | --- |
| Use an Apple Silicon Mac with macOS 26 or newer | [Install with Homebrew](#apple-silicon) |
| Build on ARM64 Linux | [Run hello](ARM64.md#build-the-compiler-and-run-hello) |
| Check sources with Python | [Run the consistency check](ARM64.md#check-the-sources-without-building) |
| Replay the proof on Linux | [Check the `cat` executable](ARM64.md#repeat-the-cat-proof-and-the-other-checks) |
| Reproduce Linux Preview 2 | [Download the tagged source](https://github.com/parasxos/rattle-arm64/releases/tag/v0.1.0-arm64-preview.2) |

Both the Linux and Apple Silicon ports use [`main`](https://github.com/parasxos/rattle-arm64/tree/main). The [integration notes](INTEGRATION.md) cover existing checkouts, deployment and archived releases.

This independent fork adds a native compiler, assembler, linker and runtime for ARM64 Linux. It includes AnTT proofs for parts of the backend and a proof about the bytes of a copy of `cat`. The [Linux certificates](arm64-evidence/dr/cases/README.md) connect specific source contracts to exact executables under a machine model. They give no general guarantee for `rattle build`.

A clean build from AnTT reproduced the tested ARM64 compiler byte for byte. The [bootstrap results](RESULTS.md#compiler-bootstrap) include the checksum and the differences between the tested source tree and Preview 2.

**[Preview 2 results and checker output](RESULTS.md)** · [Build and repeat the proof](ARM64.md) · [ARM64 backend](rattle/compiler/backend/aarch64/) · [Final theorem and its assumptions](rattle/compiler/backend/aarch64/theory/final/README.md)

To explore without a compiler build, [compare 35 archived instruction results](community/README.md#try-it) with Python.

## Apple Silicon

On an Apple Silicon Mac with macOS 26 or newer, Homebrew and the Xcode
command line tools, install the compiler and run its examples.

```sh
brew install parasxos/tap/rattle-arm64
brew test parasxos/tap/rattle-arm64
```

[Use the developer package](macos/package/dev/README.md) to compile a
single file with the native linker. To edit a running example,
[open the Homebrew scorekeeper with `rattle-live`](macos/package/dev/live/README.md)
and click through to its Rattle source.

For the earlier baseline version, [install the standalone compiler preview](macos/package/PREVIEW.md) on an
Apple Silicon Mac. The native compiler ships with the seven standard library
crates. You can build a single file or a project offline using Python and
the Xcode command line tools. On macOS 15 the launcher also needs Darwin LLD.
The compiler uses the baseline backend and builds unproved programs.
See [build inputs](macos/rebuild/SEED.md) and [measured performance](macos/bench/README.md#baseline-measurement-on-apple-m2-max).

From a source checkout, [run the LLVM scorekeeper](macos/live/README.md#start-locally-without-a-compiler-bootstrap),
[import a Rattle module in Python](macos/python/README.md) or
[call a Rust crate and C callbacks](macos/ffi/llvm/README.md).
These examples use an independent LLVM backend for a limited `u32` subset.

[Check a Boolean contract on the Mac](macos/tutorial/RELAY.md) or
[replay the code generators from archived MIR](macos/optimizer/README.md#backend-replay-from-mir).
The replay requires four pinned files from the original build archive.

[Build a Mac program](macos/README.md) with the ARM64 Linux compiler and the experimental [Darwin runtime](rattle/compiler/backend/aarch64/macos/). The [Darwin checks](arm64-evidence/wc/README.md) cover specific programs and a modeled Mach-O loader. They do not establish correctness for arbitrary Mac executables.

[Try the browser demo](https://parasxos.github.io/rattle-arm64/#demo) to compile a small integer function to WebAssembly without installing anything. The [52-second walkthrough](https://parasxos.github.io/rattle-arm64/bit-loom.mp4) introduces the [limited expression language](macos/web/README.md). [See the Mac acceptance checks](macos/coverage.tsv) and [recorded evidence](macos/evidence.tsv).
