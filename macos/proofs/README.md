# Native AnTT checking and ARM64 cat replay

The standalone checker accepts core AnTT terms and checked modules. The Rattle
example here checks exactly the release's conditional ARM64 Linux `cat`
theorem. It needs a Linux handoff to elaborate the project. Arbitrary Rattle
source, the driver execution, the macOS translation, linker, shim and final
Mach-O remain outside this proof. Read the
[original theorem and its assumptions](../../rattle/compiler/backend/aarch64/proofs/cat/README.md).

## Build on Apple Silicon

Use a trusted checkout, Python 3, Xcode command line tools and the Rust
toolchain in [antt/rust-toolchain.toml](../../antt/rust-toolchain.toml).
Commands run from the checkout root. The installer uses Cargo's frozen release
build with the upstream lock file and profiles. If the registry cache is
empty, populate it on a machine with dependency access first.

```sh
(cd antt && cargo fetch --locked)
python3 -B macos/proofs/install.py "$HOME/bin/antt-core"
"$HOME/bin/antt-core" --kernel new --show Copy.post macos/proofs/copy.core.antt
```

Choose a new file in an existing directory. To build offline from a local
vendor directory, use `(cd antt && cargo vendor --locked --versioned-dirs "$CACHE")`
on the preparation host, copy the directory intact, then pass `--vendor "$CACHE"`
to the installer. Keep it outside the checkout.

The [Mac proof workflow](../../.github/workflows/mac-proof.yml) provides
a second route to the dependency cache. Its Linux job compares the vendored
package names, versions and digests with the same Cargo.lock, checks a
frozen build and uploads only the vendored sources and checksums for five days.
Use a trusted run matching the checkout. Compare your archive's SHA-256
with the value printed by its Linux job before extracting it. Pass the
extracted `vendor` directory to the installer. The native job repeats
the build on macOS and checks the Boolean contract examples separately.

The installer runs a small independent AnTT control. Copying one bit preserves
its value. Replacing the implementation with a constant must produce
an index or type mismatch at `Copy.post`. Both checks must finish before publication.
This tests native AnTT alone. The Rattle check follows separately.

The release [checker](../../antt/crates/antt-core/src/lib.rs) requires Linux
for `--kernel proved`. On macOS we explicitly select `--kernel new`, as in the
release's `check.sh`. Native extension implementations are trusted by that
kernel. See [core-checker.md](../../antt/docs/core-checker.md).

## Prepare the Rattle inputs on Linux

In a matching clean checkout with the release's working Bazel environment and
AnTT dependencies, use a fresh destination outside the checkout.

```sh
(cd antt && cargo build --locked --release -p antt-core)
python3 -B macos/proofs/handoff.py "$HOME/cat-proof"
```

This runs upstream `check.sh` in a fresh directory, keeps the checked modules
in dependency order, then runs `verify.sh write` to enforce the upstream MIR
pin and generate the Linux ELF. Transfer the directory privately. Obtain the
printed SHA256 over a trusted channel independent of the files. A manifest
hash identifies the handoff. Its authenticity depends on your Linux builder
and checkout. The exporter includes the proof, example sources and Cargo lock
digests alongside all exported file digests. Never use an untrusted executable,
handoff, compiler, cache or checkout.

## Replay and optionally link on macOS

Set `HANDOFF_SHA256` to the trusted digest. Omit the prefix and output to run
the check alone. With a [native bootstrap](../bootstrap/README.md) installed,
this one command checks the proof, runs a negative control and builds a new
Mac executable.

```sh
python3 -B macos/proofs/replay.py "$HOME/cat-proof" \
  --expect "$HANDOFF_SHA256" --checker "$HOME/bin/antt-core" \
  --prefix "$HOME/rattle-native" -o ./cat-mac
```

A fresh run invokes the native checker twice. The positive run requires
`Program.theorem` and `Instance.theorem` to match all 14 ordered crate names
and the pinned entry point, with no axioms at either root. It keeps the
release's step and 32 GiB memory limits, extension list and two permitted
ambient axioms. The negative run changes only the entry point in the theorem
statement and keeps the original proof. The checker must return a type
mismatch on `Instance.theorem`. A timeout, parser refusal or resource error
fails the run. This control changes a theorem statement, leaving the Rattle
source unchanged.

The optional build compiles the release's standalone ELF translator with
the assembly routine from the CLI. It drops the unused CLI file writer,
links with `cross.py` and tests a 64 KiB binary copy before publishing. The
result records `mach_o_proved: false`. The theorem assumes `IsBuiltFrom` in
the modelled ARM64 Linux environment. It gives partial correctness.

Add `--cache "$HOME/.cat-checks"` to opt into local receipt reuse. Use a
private directory (mode 0700) outside the handoff. The key covers the checker,
policy scripts, flags and trusted manifest digest. Each reuse validates all
input hashes and parses both stored transcripts again. It reports reused
evidence. This saves kernel runs, makes no new proof and provides no
protection against a malicious writer to your private cache. Omit the option
for a fresh run.

## Tests

```sh
python3 -B macos/proofs/test_proofs.py -v
```

Set `RATTLE_CORE` to the native checker path to run the real control.
Set `RATTLE_CAT_BUNDLE` and `RATTLE_BUNDLE_SHA256` as well for fresh replay
and reuse. Add `RATTLE_NATIVE_PREFIX` to also test the link and binary copy.
Missing prerequisites cause explicit skips. For source overlays, set
`RATTLE_PROOF_ROOT` to the matching repository root in tests and pass
`--root` to the commands.
