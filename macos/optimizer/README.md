# Native Rattle Quick and O3 object builds

These commands exercise the ARM64 object generators in this release. They
build a small unproved CLI on Apple Silicon using the compiler's own
`bodies`, `config` and `notes` modules. A local error formatter replaces
one import from the verdict writer. The driver accepts interfaces, bodies,
optimized objects and unproved links. It has no proof commands.

Rattle Quick and Rattle O3 both generate ARM64 code. The [direct LLVM tool](../llvm/README.md) handles a separate subset.
Clang assembles the Mac image. It does not optimize the Rattle program.
The regular hosted CLI needs additional Rust/AnTT integration.

## Capture the matching compiler sources

Use a trusted checkout and the Linux handoff from
[the bootstrap](../bootstrap/README.md). Run immediately after
`macos/rebuild/inputs.py` in the same Linux build, while the three
generated source crates are present. For an older pristine handoff, the
[regeneration procedure](../rebuild/REGENERATE.md) can attach both captures
using its `--optimizer` option.

```sh
python3 -B macos/optimizer/capture.py "$HANDOFF"
```

This saves the extra compiler sources under `$HANDOFF/optimizer`. Transfer
the entire handoff privately. Check the printed SHA256 of
`optimizer/manifest.json` against the Linux builder before use. The
release's 16 digit compiler identifier is an additional compatibility
check. Establish trust in the checkout, compiler and files separately.

The source graph must agree with the 218 labels captured by
`bootstrap/steps.sh`. The ID is recomputed over both source sets using the
release's path normalization and sort order. It includes the generated
ARM64 listings and the logic hashes and excludes the identifier's own
source. The optimizer needs 199 release crates. Of these, 80 come from
the two matching native baseline builds and 119 are newly compiled.

## Build and run on Apple Silicon

Use the output of [the native rebuild](../rebuild/README.md) as
`REBUILT_PREFIX`. The destination must be new.

```sh
python3 -B macos/optimizer/install.py "$REBUILT_PREFIX" "$HANDOFF" "$OPT_PREFIX"
python3 -B macos/optimizer/compile.py "$OPT_PREFIX" macos/hello.rt --mode quick -o ./quick
python3 -B macos/optimizer/compile.py "$OPT_PREFIX" macos/hello.crates --mode o3 -o ./o3
./quick
./o3
```

The installer builds the driver, generates the seven library crates'
bodies, compiles each library in both modes and runs two hello programs.
A failure prevents publication. `optimizer.json` records the inputs, file
hashes and the hashes of the executed programs. App builds check the
installed files and accept the same source forms as
`macos/bootstrap/build.py`.

Quick selects the release's default development object policy. O3 selects
`-O3 --no-fallback` for each crate. This refuses retries at a reduced
budget. Both generators may still decline individual functions and the
driver requests `--notes` to report them. The driver uses one worker. O3
needs about 9 GiB of virtual address space for its tables. No benchmark or
proof follows from choosing a mode.

## Full compiler object stage

To isolate the step before the hosted image, use a separate destination.

```sh
python3 -B macos/optimizer/install.py "$REBUILT_PREFIX" "$HANDOFF" "$OBJECT_PREFIX" --objects-only
```

This builds the 138 remaining release crates and saves 218 complete
baseline artifact sets, `antt.shims` and `rattle.imports` under `full/`.
To also install and test the optimizer in one run use `--full-objects`
instead. The upstream next step in
[bootstrap/steps.sh](../../rattle/bootstrap/steps.sh) builds a Linux musl
image with Rust and AnTT. These commands stop before that step and
record `hosted_cli: false`.

## Tests

```sh
python3 -B macos/optimizer/test_optimizer.py -v
```

The source tests read the release graph and compare the hash implementation
to the original shell script where `sha256sum` is available. Set
`RATTLE_OPT_TREE` to an alternate matching `rattle/` source directory in
an overlay checkout. Set both `RATTLE_REBUILT_PREFIX` and
`RATTLE_OPT_HANDOFF` for the native integration test. Add
`RATTLE_FULL_OBJECTS=1` to include all 218 object sets. The integration
test skips when its real inputs are unavailable.

## Compare independent native builds

Keep both Mac builds of the baseline compiler. For each stage the next command
uses that compiler and its own 80 shared crate outputs to compile the other
138 crates. It also builds the optimizer and runs the Quick and O3 controls
from each stage. The destination must be new.

```sh
python3 -B macos/rebuild/native.py "$NATIVE_PREFIX" "$HANDOFF" "$REBUILT_PREFIX" --keep-first
python3 -B macos/optimizer/stages.py "$REBUILT_PREFIX" "$HANDOFF" "$OPT_PREFIX"
python3 -B macos/optimizer/test_stages.py
```

The comparison recomputes 656 hashes per stage for the full crate graph
(218 sets of three files, plus imports and shims). It checks the signed
baseline and optimizer executables with codesign and compares their hashes,
the optimized libraries and two compiled hello programs. Any mismatch stops
publication. The second build and the two inventories in `stages.json` are
retained. A matching inventory does not imply a theorem or a linked hosted
CLI with AnTT. The native optimizer executable uses 199 of the 218 crates.

`GRAPHS` in [capture.py](capture.py) lists both counts for each source graph
reviewed so far. The Mac build stops at a graph of another size, so a change
that adds or removes a compiler crate has to add the new counts there.
`check-arm64.py` fails until it does.

## Backend replay from MIR

`mir_replay.py` tests the code generators separately from the source compiler.
It requires four trusted files from the original ARM64 build archive. Those
files are neither distributed here nor required for the source build above.
The [script](mir_replay.py) lists the exact digests. The directory must contain
`baseline-builder` (ARM64 ELF), `baseline-builder.mir`, `o3-builder.mir`
and the [pinned cat.mir](../../rattle/compiler/backend/aarch64/proofs/cat/verify.sh).
Use Apple Silicon, Python 3, Rust, the Xcode tools and Darwin LLD.

```sh
python3 -B macos/optimizer/test_translator.py -v
python3 -B macos/optimizer/mir_replay.py "$ARCHIVE" results.json
```

The first command uses a tiny synthetic file. It checks ordinary and named
system calls, literal words inside the executable section, and malformed
symbol tables. The second runs the archived workload.

1. Compile the Mac assembly writer with rustc after removing its Rattle
   annotations and replacing its outer file reader and writer.
2. Convert the trusted baseline compiler to a signed Mac executable. Run
   this compiler on its own MIR. Require exact agreement on both the ELF
   and the linked Mach-O before continuing.
3. Build the optimizer with that baseline compiler. Use the resulting
   Mac program to compile its own MIR. Check against the original O3 ELF
   digest, then translate, link and execute this second optimizer.
4. Compile cat with all three backends, compare the two optimizer outputs
   and check three binary copies with each program. Compare the instructions
   for `cat::copy`, `cat::main` and `cat::write_all` with the original ELF.
   Require a rejection after changing one instruction in a disposable copy.
   Save a new JSON report.

The [recorded run](mir-result.json) on an M2 Max with macOS 27.3 shows
the input and output hashes and the selected instruction offsets. The
two optimizer builds emitted identical cat executables. Signed program
hashes may change with the SDK or toolchain.

This experiment runs code from local inputs with the user's permissions.
It checks neither the source front end nor an AnTT proof. An ELF match
does not extend any Linux theorem to the Mac.
