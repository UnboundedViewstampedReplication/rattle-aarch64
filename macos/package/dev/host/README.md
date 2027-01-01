# Hosted compiler and proof tools

Use the installed `rattle --help` to see the full compiler's commands.
`rattle-mac hello.rt --quick --unproved -o hello --run` selects its Quick generator, and no theorem
covers that build.
The compiler reads the library sources in the same installation. Apple
Command Line Tools or Xcode supplies the SDK, assembler and program linker.

`rattle-mac app.crates --prove -o checked` requires a successful Rattle
verdict on the program MIR. Add `--run` to run a successful build. Use a
fresh output name, trusted sources and an unchanged project while building.
The compiler checks proof inputs. Starting with 0.3.1, the driver passes
the bytes accepted by the MIR verdict straight to the baseline generator.
Edits to imported modules after that verdict cannot enter the output.
Build again to pick up such edits. The driver still rejects changes to the
manifest or crate roots and assumes trusted tools and a private work area.

## What the proof checks

The proof run checks 42 logic libraries from pinned inputs, then checks
contracts, theorems and typing for dependencies in manifest order. The
program theorem and the dependencies feed `verdict --mir`. The library
settings follow the release's `rattle/bazel/proofs.bzl` and the seven
`rattle/library/*/BUILD.bazel` files. Standard library theorems are sliced.
The verdict type checks the part that the program uses. It can reject a
reference that a theorem omits. These 12 upstream modules are excluded from
the general proof claim.

| Crate | Upstream exclusions |
|---|---|
| core | any-outline-unproved, mem-unproved, object-unproved, slice-disjoint-unproved |
| alloc | alloc-unproved, object-unproved, vec-unproved |
| std | error-unproved, object-unproved, rc-object-counts-unproved, string-unproved, sync-arc-object-counts-unproved |

## Project specifications and proof terms

With 0.3.2 or newer, try the [example project](project-example) from the
repository root. Its main function promises to return `specs.status`.
The specification defines that value as zero, and the proof uses `omega`.

```sh
rattle-mac macos/package/dev/host/project-example/app.crates --prove -o ./checked --run
```

For a crate rooted at `app/src/main.rt`, put the specification in
`app/specs/Lib.antt` and the proof in `app/proofs/Lib.antt`. For a root
outside a directory named `src`, put those directories next to the root
file. Give each crate with its own proof files a separate directory.
The driver reads nested `.antt` files too. It exposes `lemmas/` as
`Lemmas/` in the specification and shares `proofs/Impls.antt` and
`proofs/Impls/` with the specification. Use regular files without symlinks.

The driver uses the bundled automatic tactic only when a crate has no
proof files. If a custom proof fails, the compiler points to the source
and the driver stops before publishing an executable. The driver selects
no trial, axiom override, untracked output or additional unproved module.

## What reaches the executable

A verdict concerns the ARM64 Linux model used by Rattle. The driver keeps
the exact whole-program MIR in memory and sends it on standard input to
[`rattle-emit`](emit.rt). The emitter decodes that program, uses the baseline
generator and translates its ARM64 image to Mac assembly. It has no project
path or source fallback. A kit with `bin/rattle-native` does not use the emitter:
a second run of the verdict writes the compiler's own AArch64 executable, and the
[native linker](../../../native/README.md#a-proved-program-without-apples-tools)
links it. Only the separate Quick path calls `build --unproved`.

Before linking and again before publishing the signed executable, the
driver checks SHA-256 digests of the verdict file, emitter, manifest,
crate roots, project proof inputs and emitted assembly. It also checks the
list of project proof inputs before publishing. A mismatch stops the build.
These checks do not establish a theorem about code generation, the compiler, assembly,
Darwin runtime, linker or executable.

Library proofs can take many minutes and several GB. No verdict is downloaded.

## Crates proved side by side

The driver proves one crate at a time. `RATTLE_PROOF_JOBS=3` lets it prove
up to three at once, each only after every crate below it has passed. The
checker gets 5 threads for each. A crate's steps run in their usual order,
and the program's theorem and verdict come last. After a failure no other
crate starts, there is no verdict, no program is written and no record is
kept.

Memory adds up. The largest command seen for one crate took 9.2 GiB (`core`)
and 5.1 GiB (`std`), so allow that much for each job. Every other crate is
above `core`, which is therefore proved alone.

With the whole standard library, 3 jobs gave the same MIR as 1, in 998 s
against 1,840 s. The load of the machine differed between the two runs, so
this is no measure of the speed gained.

```sh
python3 -B macos/package/dev/host/jobs_control.py "$PREFIX"
```

The test proves a library, its caller and an unrelated sibling with 1 job and
with 4. Both have to run the same commands and give the same MIR, and with 4
two crates have to run at once. It then gives the library a false
postcondition and requires, with 1 job and with 4, that its caller never
starts and that no verdict runs and no record is kept. It is a test, not a
proof.

## Reuse of crate proofs

The driver keeps the checked interfaces, contracts and theorems of each
dependency crate in `~/Library/Caches/rattle/proofs`, so an unchanged crate
is not checked again. `RATTLE_PROOF_CACHE` names another absolute directory,
and `RATTLE_PROOF_CACHE=off` keeps nothing. A record is reused only while the
compiler, the checker, the driver scripts, the logic libraries, the command
options, the records of its dependencies and every file that the compiler
read for it are unchanged, and no second module file has appeared. Its
stored outputs have to match their SHA-256. The program's own theorem and
the verdict run every time, and only a successful verdict stores records.
The output of the logic step, which checks the logic libraries, is kept in the
same place and under the same conditions, one record for all programs. A
change to it, to a logic library or to the compiler makes the step run again.

A kit may carry records of its own in `share/rattle/proofs`, filled when it is
packed with `RATTLE_PROOF_CACHE` naming that folder. They are read after the
user's records, under the same conditions, and nothing writes there. They name
no place of installation. Their digests find damage, not a change by someone
who can write to the kit, who could change its compiler as well.

Each record names the run that proved it, `RATTLE_PROOF_RUN` if it is set.
A later run that reuses it keeps that name, and prints at its end how many
crates and steps it reused and from which runs. A record is found by its
crate and the crate's source path, and accepted by its key, so it does not
matter how the crates are dealt to jobs or what the jobs are called.

```sh
python3 -B macos/package/dev/host/recover_control.py "$PREFIX"
```

The test proves four crates in one job, then splits them into two jobs with
other names. Every job starts with an empty work folder, and both jobs have to
fetch every crate and credit the first run. After a missing file, a changed
postcondition or a flipped byte, only what it touches is proved again. A job
that fails stores nothing. The library crates of the test are its own: splits
of the real standard library are not tried. It is a test, not a proof.

```sh
python3 -B macos/package/dev/host/cache_control.py "$PREFIX"
```

The test checks a library, its caller and an unrelated sibling. It changes
only a postcondition and requires the library and the caller to be checked
again while the sibling is reused. It puts a stale record back and flips one
byte in a stored theorem, and requires both to be refused. Every accepted
run has to give the same MIR as a check without a cache, and a false
postcondition has to be refused with the cache full. It passed on December 27,
2026 on macOS 27.3 with the 0.3.2 compiler. It is a test, not a proof.

A second test changes one input at a time, where the library has a proof
term of its own, and compares the warm check with a fresh one.

```sh
python3 -B macos/package/dev/host/invalidation_control.py "$PREFIX"
```

It breaks and then rewrites the proof term, widens the library's interface
and then changes it so that its caller no longer fits, kills a check while
the caller is proved and replaces the compiler with a copy under another
signature. A refused project has to give the same diagnostic warm and fresh,
and an accepted one the same MIR.

Limits. The directory has to belong to you and be closed to others. Records
carry checksums, not signatures, so whoever can write there is trusted like
whoever can write the installed compiler. The test uses the empty prelude,
not the standard library. Nothing is evicted: there is one record for each
crate name and source path.

## A library check from a copy of its inputs

```sh
python3 -B macos/package/dev/host/isolated.py "$OUT" --seed "$CLI" --bundle "$BUNDLE" \
  --library "$LIBRARY" --shims "$SHIMS" --vendor "$VENDOR"
```

This builds the compiler from a trusted seed CLI and the AnTT checker from its source, then checks the seven
libraries with them, with no cache of crate proofs. The seed, the [source bundle](../../../rebuild/REGENERATE.md),
the Rust library and its shims are those of a [compiler generation](../../../hosted/GENERATIONS.md), and the
vendor folder holds the checker's crates. The seed and the prebuilt Rust library are given and trusted, not
rebuilt from nothing. The library only links the generations: the compiler that checks has a bridge built from
the copy.

Both stages work on a copy in `OUT/in`: the files that Git lists under `antt`, `x86-model`, `rattle` and
`macos`, without documentation, the two licence files and what the command names. The key is made of their
digests, the macOS build, the SDK, the linker and the versions of Python, Rust and Clang. A sandbox profile
denies a stage every file but those of the system, the installed tools and `OUT`, and denies the network. A
missing input stops the run. A result is stored under its key in `~/Library/Caches/rattle/isolated` (`--store`),
and a later run with an equal key prints which run proved it and proves nothing. On APFS the copy is a clone
and takes little space. A full run needs about 10 GB for what it builds.

```sh
python3 -B macos/package/dev/host/isolated_control.py
```

The test has stand-ins for the two stages and the four inputs outside the checkout. The sandbox refuses a
stage the checkout and the home folder. An edit of an excluded file reuses the result; one of the library, the
logic, the checker, the compiler, a script, the seed or the vendor folder, or another macOS build, runs again.
A missing library file, script or seed fails, and a changed record is refused. It removes each
copy after its check. One clone and one copy, both APFS clones, took 63 MB when measured alone; the peak
of the whole control isn't measured.

Limits. The installed tools and the system stay readable, and the key names them by version or digest only,
not every file of them. `sandbox-exec` is deprecated by Apple. A record carries a checksum, not a signature.
The result is the library check, not a program's verdict.

## Check new library sources with a pinned toolchain

```sh
HOST=macos/package/dev/host
python3 -B "$HOST/pinned.py" pin "$KEY" > pin.json
python3 -B "$HOST/pinned.py" check pin.json --kit "$OUT/kit" "$NEW"
```

`KEY` and `OUT` are those of an `isolated.py` run. The check takes that run's compiler, checker and logic
and the library sources of this checkout, in the same sandbox. The pin names the run, its commit and the
digests of both binaries. It refuses a run that has no whole record, was of uncommitted sources or of a
commit outside this history, a binary with another digest, changed logic, and another set of library crates
or dependencies. It lists every file under `antt` and `rattle/compiler` that differs from the pinned commit.

The result says that it was checked by a pinned toolchain, was not accepted by the current compiler and is
not a full run. It goes to `NEW/pinned-check.json`, never to the store of runs, so it can't be reused as one
or pinned. `python3 -B "$HOST/pinned_control.py"` tests the refusals with a stand-in for the run.

## Rebuild the hosted inputs

Start with a trusted [complete generation](../../../hosted/GENERATIONS.md)
and the exact prepared Rattle sources for that generation. Independently
check the generation receipt before using it. The bridge build here uses
Python 3.11+, Apple Silicon, macOS 26 or newer, the Apple SDK, stable
`cargo`, `rustdoc` and `rustc` 1.100.1, the release's locked Cargo vendor
directory and Darwin LLD. Use a fresh staging directory. Set `RATTLE_LLD`
if the linker is outside the normal search path. Installed program builds
on macOS 26 use the Apple linker.

```sh
HOST=macos/package/dev/host
python3 -IB "$HOST/inputs.py" "$STAGE" --sources "$SOURCES" \
    --generation "$GENERATION/generation.json"
python3 -IB "$HOST/compile.py" "$STAGE" --generation "$GENERATION" \
    --receipt-sha256 "$RECEIPT_SHA256" --vendor "$VENDOR"
```

The script verifies the generation's crate inventory and uses its generated
AnTT bindings. It builds the standalone checker from the original locked
source and runs passing and failing controls. For the embedded bridge it
adds Darwin executable identification to a temporary copy of AnTT. The
mapped Mach-O commands and UUID must agree with the process executable,
then the key incorporates a SHA-256 digest of the signed file. Any identity
failure retains upstream's per-process fallback. Neither the kernel nor the
proof rules change. Stable Rust uses explicit source path remapping. The
Rust bridge and standalone checker target macOS 13, while the final hosted
CLI and installed developer kit target macOS 26.

The host link checks the generation's joined image, ELF, emitted assembly,
writer identity, imports, syscall stubs, signature and dynamic libraries.
Inputs and toolchain details including Rust flags can change the output hash
between rebuilds. This recipe makes no binary identity claim for a rebuild
with a different toolchain or paths.

To rebuild only the proof driver from the same trusted generation, use an
empty staging directory. The emitter links the transitive closure of eight
direct dependencies from the checked generation inventory.

```sh
python3 -IB "$HOST/compile.py" "$STAGE" --emitter-only \
    --generation "$GENERATION" --receipt-sha256 "$RECEIPT_SHA256"
python3 -B macos/package/dev/resources.py rattle-driver-0.3.2.tar.gz \
    --emitter "$STAGE/share/rattle/host/rattle-emit"
```

Use the developer package's resource builder to stage the binaries,
library, logic and launcher scripts alongside the regular kit. Run the
following against the resulting complete prefix.

```sh
python3 -IB "$HOST/control.py" "$PREFIX"
"$PREFIX/bin/rattle-mac" macos/hello.rt --quick --unproved -o quick --run
"$PREFIX/bin/rattle-mac" macos/hello.crates --prove -o checked --run
```

The first command exercises the installed helper with a three-crate test
graph. Its minimal prelude comes from the upstream prover tests. The helper
checks the crate returning zero and a main that calls it, runs the signed
result, then separately rejects a function that promises zero but returns
eight. The final command is the full standard library check.

## Test the installed project proof driver

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
"$kit/tools/python3" -IB macos/package/dev/host/project_control.py "$kit"
```

This runs the example with the minimal test prelude for `core`. It checks
the signature and exit status, then replaces `omega` with `8` in a temporary
copy. The test requires an error at `proofs/Lib.antt:5:32` and no executable
from the failing build. The ordinary command above uses the installed library.

## Check a library while editing

A `.crates` project that has no `main` can be checked as it is, with 0.3.2's compiler and this driver:

```sh
rattle-mac macos/package/dev/host/library-example/lib.crates --prove --library
```

Every crate gets its interface, contracts, theorem and typing checked. No verdict runs and no program is
written, so this does not say that a program using the library will be accepted. A false contract is reported
with its file and line, and unchanged crates below come from the cache.
On an M2 Max with macOS 27.3 the example took 673 s and 6.3 GB of memory with an empty cache, `core`
included, and 25 s to refuse an edited postcondition with `core` reused. The Mac was busy with other work.

```sh
python3 -B macos/package/dev/host/library_control.py "$PREFIX"
```

The test checks the example with the empty prelude, then changes the postcondition and requires a refusal at
the proof term, and without that proof at the function. It is a test, not a proof.

## Prove an exit status

The [example](exit-example/answer.rt) is a total program whose `main` promises
to return 42. With 0.3.2 or newer, try this from the repository root, with
`rattle-mac` and its Python 3.11+ on the path.

```sh
python3 -B macos/package/dev/host/exit_control.py "$WORK"
```

The control runs `rattle-mac answer.rt --prove -o answer --run`, which has to
exit with 42, and then the signed file that it published, which has to do the
same without output. It then changes one line so that `main` returns 43 under
the same promise. The command has to refuse that at the goal `returns`, name
the value 43, exit with 1 and leave no program.

On December 27, 2026, 0.3.2 with the full standard library printed this on an
M2 Max with macOS 27.3. The run took 71 minutes at low priority on a busy
machine, up to 6.7 GiB of disk and 7.1 GiB of memory.

```
PASS accepted: exit status 42 twice, SHA-256 575c8ebecb7501ea43e7070208a8a03c7c6d231ef83ff4c3110bd02f0114a64a, 2296 s
PASS changed: refused with status 1 and no program, 1962 s
```

The compiler's report on the changed program includes these lines.

```
goal returns, line 14 : ⟦result ≡ 42⟧ where result = identity.result
  -- The hypotheses hold, and the goal fails, where it asks for [..], at `known.identity.result` = `43`
```

The installation was unpacked from the archives that the public formula pins,
with their hashes checked, and not by `brew install`. A third case, `endless`,
replaces the body of `main` with `loop {}`. It was refused with the empty test
prelude, for want of a measure that falls, and has not been run with the full
library. The verdict is about the program's MIR in the ARM64 Linux model, with
the library exclusions listed above. No proof covers the Mac executable.

## Replay a contract counterexample

The [example](counterexample/larger.rt) is a total function that promises the
larger of two `u32` numbers. With 0.3.2 or newer, try this from the repository
root, with `rattle-mac` and its Python 3.11+ on the path.

```sh
python3 -B macos/package/dev/host/counterexample_control.py "$WORK"
```

The control swaps the function's two results and requires `--prove` to refuse
them, to name the broken promise and to give values for both arguments at
which AnTT's kernel has computed that it fails. It then builds the same bytes
with `--quick`, runs them on those arguments and requires another result than
the promised one. Last, it proves the unchanged example and runs that on the
same arguments, the swapped pair and two pairs at the top of the range.

On an M2 Max with macOS 27.3, 0.3.2 and the full standard library printed this
in 61 minutes, on a machine that was busy with other work.

```
PASS refused: goal returns, result ≡ max a b, fails at a = 0, b = 1, 1788 s
PASS replayed: the same source returns 0, and 1 was promised
PASS proved: the right version returns 1 there, 1842 s
```

The compiler's report on the wrong version includes these lines.

```
goal returns, line 8 : ⟦result ≡ max a b⟧ where a = args.a, b = args.b, result = if-a-b.value
  -- The hypotheses hold, and the goal fails, where it asks for [..]
  -- at `Prim.Native.Nat.max known.args.a known.args.b` = `1`, `known.args.b` = `1`, `known.args.a` = `0`, `known.if-a-b.value` = `0`
```

A refused proof leaves no program, so the replay runs an unproved build of the
refused source. The verdict on the right version is about its MIR, with the
library exclusions listed above. No proof covers either Mac executable.

## Imported module regression on Apple Silicon

On macOS 27.3, `control.py` changed an imported function from returning 0
to returning 8 immediately after the verdict. The 0.3.0 source rebuild
had returned 8. The 0.3.1 emitter received the exact accepted bytes once
and the executable returned 0. Run `python3 -IB "$HOST/test_mir.py"` for
the separate failure tests. These inject changes to the MIR, a crate root
and the assembly and simulate a failed emitter. No output may be published.

The new emitter also consumed the 130,269-byte standard-library MIR with
the SHA-256 in [the original receipt](verified.json). The signed executable
printed `Hello from ARM64`. This reused the original verdict. The fresh
three-crate controls above use the minimal prelude.

## Historical 0.3.0 result on Apple Silicon

[The 31-stage receipt](verified.json) records the checked program and
library inputs, linked MIR and negative control for the 0.3.0 compiler.
The public compiler and proof tools ran the stages with independent
library work scheduled in parallel. The project theorem and verdict used
the installed driver's arguments. The resulting MIR was 130,269 bytes.
A deliberately false return contract failed before producing a theorem.
This was a staged run. The ordinary cold command above runs the stages
sequentially and can take longer. The signed program printed
`Hello from ARM64`. It was compiled separately from the same sources.
