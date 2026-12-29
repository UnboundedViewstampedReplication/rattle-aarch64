# Rebuild the full hosted compiler on Apple Silicon

[generations.py](generations.py) uses a native, signed, full Rattle CLI to
compile the 218-crate graph, generate the AnTT bindings and import table,
and link a new full CLI. Each generation also compiles a fresh library
and hello program with that new CLI. The comparison tests whether one
compiler can produce itself with the same build tools and bridge.

Every Rattle build here is **unproved**. Running the compiler, checking a
Mach-O signature and comparing output bytes establish no theorem about the
guest program, compiler, host ABI or runtime.

## Inputs

* Use a trusted checkout, Python 3.11+, Apple Silicon, Xcode command line
  tools, a native `rustc` and Darwin LLD. [macho.py](../macho.py) accepts
  `SDKROOT` and `RATTLE_LLD`. Leave room for several gigabytes of build
  inputs, intermediates and retained artifacts.
* Supply a trusted hosted Mac CLI with the complete baseline, link, imports
  and shims commands. The [stage zero bridge](ARCHIVE.md) describes one way
  to obtain it. The smaller bootstrap alone cannot run these steps.
  `CLI_SHA256` is the independently verified SHA-256 of that CLI.
* Use the [three generated crates](../rebuild/REGENERATE.md) in `BUNDLE`.
  `MANIFEST_SHA256` pins the bytes of its `SHA256SUMS`. `SOURCE_ID` is the
  reviewed 16-hex compiler ID for this checkout, using the release's source
  hash convention. If only that generated ID needs updating, explicitly add
  `--refresh-source-id` to each build after reviewing the source differences.
  This updates the temporary copy. It does not regenerate the tables or logic
  hashes. The compiler ID is a version marker. The reports independently
  record full SHA-256 digests for every materialized file and graph description.
* By default [native.py](native.py) uses the checkout's AnTT facade and
  [pinned Rust nightly](../../antt/rust-toolchain.toml) to build the host
  library separately in each generation. The Rust toolchain, rustup and
  Cargo dependencies must already be available locally. Cargo runs offline
  and verifies the registry dependencies against AnTT's lockfile before
  its locked release build.
* Alternatively pass all four of `--library`, `--library-sha256`, `--shims`
  and `--shims-sha256` to every build. These pin a trusted arm64 Darwin
  static archive and its corresponding Rust shim source. Each generated
  binding must match that source byte for byte, allowing only the two known
  generator comments on the first line. The exported symbols must also match
  exactly. This mode reuses a library. Symbol matches cannot authenticate
  how that library was built or prove its behavior.

All inputs run with your own permissions. Ad hoc signatures and recorded
digests do not authenticate the publisher. Obtain the expected digests
separately from trusted sources.

## Run

From the checkout root choose an empty work directory outside the source
tree. Keep the checkout, generated bundle, SDK, compiler host tools and
bridge inputs fixed. In Bash, using the variables above, run the following.

```bash
set -eu
runner=macos/hosted/generations.py
flags=(--manifest-sha256 "$MANIFEST_SHA256" --source-id "$SOURCE_ID" --jobs 2)
# For an older source ID after reviewing the changes, uncomment this line.
# flags+=(--refresh-source-id)
# For a prebuilt archive, uncomment both lines.
# flags+=(--library "$LIBRARY" --library-sha256 "$LIBRARY_SHA256")
# flags+=(--shims "$SHIMS" --shims-sha256 "$SHIMS_SHA256")

make_generation() {
    python3 -B "$runner" build "$1" "$BUNDLE" "$2" --cli-sha256 "$3" "${flags[@]}"
}
compiler_digest() {
    python3 -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["outputs"]["rattle"])' "$1/generation.json"
}

make_generation "$CLI" "$WORK/one" "$CLI_SHA256"
make_generation "$WORK/one/rattle" "$WORK/two" "$(compiler_digest "$WORK/one")"
make_generation "$WORK/two/rattle" "$WORK/three" "$(compiler_digest "$WORK/two")"
python3 -B "$runner" compare "$WORK/two" "$WORK/three"
python3 -B macos/hosted/test_generations.py
```

The first generation can carry earlier compiler headers and generate
different instructions. Comparing the second and third avoids assuming
that an older seed already implements the current code generator. If your
seed already has the current code generator, first and second may match.
Use only completed builds and fresh destination names. Failure leaves an
incomplete directory for inspection.

## Resume a stopped build

Compiling the crates of a generation took 13 to 19 minutes with two jobs on
a busy M2 Max. Add `--checkpoints DIR` to `build` to keep each finished crate
in a private folder. If the build is stopped, run it again with the same
folder and a new generation name. It copies the kept crates and compiles the
rest. The link, the Rust bridge and the smoke test always run again.

```bash
python3 -B "$runner" build "$CLI" "$BUNDLE" "$WORK/retry" --cli-sha256 "$CLI_SHA256" \
  "${flags[@]}" --checkpoints "$HOME/Library/Caches/rattle-generation"
```

A checkpoint is one file with a crate's interface, codegen interface and
object. Its name is a hash of the seed compiler, the Python scripts of the
build, every file in the crate's source folder and the same for each
dependency, so a changed input leaves the old file unused. The file appears
by a rename once the crate is complete, and its SHA-256 is checked before
use. A damaged one is compiled again. `generation.json` lists the crates
that came from checkpoints under `reused`.

Keep the folder outside the checkout, on the volume of the generation. It is
never cleaned, so delete it when the build is done. Trust it as you trust the
compiler, because someone who can write there can also forge a checksum.

[resume.py](resume.py) tests this with the full compiler. It takes the
arguments of `build` and a new work folder.

```bash
python3 -B macos/hosted/resume.py "$CLI" "$BUNDLE" "$WORK/resume" --cli-sha256 "$CLI_SHA256" \
  --manifest-sha256 "$MANIFEST_SHA256" --source-id "$SOURCE_ID" -o result.json
```

1. It makes a clean generation without checkpoints.
2. It interrupts a second build after 60 crates. The crates under way finish,
   so this build stops between crates. It kills a third build after 130
   crates together with its compilers, in the middle of a crate.
3. It changes one byte of one checkpoint and builds again. Every kept crate
   but that one must be reused, and all files must equal the clean
   generation's (`compare --same-seed`).
4. In a copy of the checkout it changes an error message of the `resolve`
   crate. Exactly the crates with a changed source and those that depend on
   them must be compiled again, and the result must equal a clean generation
   of the edited sources. Both compilers then report an unknown name, each
   with its own message.

This passed on an M2 Max with macOS 27.3 on 2026-12-27, for the compiler
sources of main at `e8befd42a` with a supplied Rust library. The compiler had
214 crates and a generation 648 files then. [The report](resume-results.json)
has the digests and tools. It used the two scripts of `790d220dc`. Since
then they take the number of crates from the sources, and two checks of a
stopped build are less strict, so this run meets today's checks too.

| Build | From checkpoints | Seconds |
|---|---|---|
| Clean | 0 of 214 | 786 |
| Interrupted at 60 crates, 62 kept | 0 | 324 |
| Killed at 130 crates, 130 kept, one crate half written | 62 | 144 |
| Resumed with one damaged checkpoint | 129 of 214 | 373 |
| Clean, edited source | 0 of 214 | 886 |
| Resumed, edited source | 205 of 214 | 296 |

The edit gave other object files for `resolve`, `cli` and `compiler_source`,
so a stale copy of one of these would have failed the comparison. The other
six of the nine crates came out as before. These are single runs beside other
work, with a load average of about 90, so the times are no benchmark.

Only the crates are kept. A Rust library that Cargo builds starts over after
a stop, and the test has not covered that mode. It has not covered a real
power failure either. All builds are unproved.

`python3 -B macos/hosted/test_resume.py` runs the same stops in seconds with
a stand-in for the compiler.

## What is checked

A completed directory has `generation.json`, 218 each of `.interface`,
`.codegen-interface` and `.object`, `antt.shims`, `rattle.imports`, the
signed `rattle`, its help text, `hello.s` and the signed `hello`. The latter
must print exactly `Hello from ARM64` and a newline, with no error output.
The comparison rereads the 660 retained outputs and compares every byte,
including signatures and UUIDs. Outputs at corresponding paths must be
independent files. It requires the second seed's digest to equal the first
signed result. Content identity alone cannot establish wall-clock order.
The runner compares all materialized sources, the ordered graph, recorded
host inputs, tool versions, bridge configuration, and digests for the
temporary ELF, assembly, translator, object files and intermediate link.
When Cargo runs separately, both static archive digests are recorded.
Unlinked archive metadata is outside the equality check.

The hosted link preserves the guest distances and uses a Rust build of
the checkout's `macos.rt` assembly routine. If the executable segment has
too little space after the code, it puts the stubs in the executable host
section `__TEXT,__rat_stubs`.
The [verifier](writer.py) checks every guest text byte against the ELF, allowing only
direct branches at identified system calls. It checks each stub's return
address, the import entry and jump forms, data contents, segment distances
and protections. The default table has 141 AnTT imports and eight libc
imports. The native fixture tests both an exact fit and a zero-byte gap.

The seed and resulting CLIs must pass strict macOS signature verification
and reference only libSystem, libiconv, Security and CoreFoundation as direct
dynamic dependencies. Hello may reference only libSystem. This checks load
commands on disk. It neither pins the OS's transitive libraries nor verifies
all runtime behavior. The result covers the tested toolchain and machine.
It does not establish cross-host reproducibility or independently bootstrap
the Rust toolchain.
