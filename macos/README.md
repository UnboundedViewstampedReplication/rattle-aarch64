# Rattle ARM64 on Apple Silicon

[Install the developer package](package/dev/README.md) on macOS 26 or newer
for native single-file builds, live reload and AppKit source navigation.
The [standalone baseline archive](package/PREVIEW.md) is also available.
For the source and build procedure, see [the Mac bootstrap](rebuild/SEED.md).
The [Darwin library](darwin/BINDINGS.md) and [function viewer](inspect/README.md)
use separate developer builds.

Start locally with the [live score keeper](live/README.md#start-locally-without-a-compiler-bootstrap),
[Python module](python/README.md) or [C and Rust example](ffi/llvm/README.md).
Their direct LLVM compiler supports a small unsigned integer subset of the
Rust dialect. Use the bootstrap or cross compiler for general programs.

The cross compiler runs on ARM64 Linux. Apple's tools then assemble and sign
the program for a Mac. The runtime implements a subset of the Linux interface
using Darwin calls. **No proof covers a Mac executable.**
One theorem follows the [linked words of a baseline program](../rattle/compiler/backend/aarch64/proofs/refinement/macrun/README.md)
through its first supported calls, under a trusted description of macOS, the gate
and the shim. It says nothing of the Mach-O file or of Apple's tools.
Use trusted sources, compilers and images only.

[Build the experimental bootstrap compiler](bootstrap/README.md) to try the
standalone baseline path. Its Linux stage builds a small compiler and a matching
library. The Mac stage must pass a native compilation test before installation.
That compiler does not include the prover or optimizers.

[Install the Mac checker and build a relay](tutorial/RELAY.md) to try a
Boolean contract, a failing edit and a repair. The [arithmetic lesson](tutorial/README.md)
uses the general compiler and requires Linux for its proof steps.

## Native developer tools

If you have matching local ARM64 build products, the [hosted compiler
bridge](hosted/ARCHIVE.md) can build a signed Mac compiler and check real
source projects. Use the [Quick and O3 comparison](hosted/QUICK.md) to
repeat a four-way test, or inspect the [three-language sieve
measurements](bench/README.md#baseline-measurement-on-apple-m2-max).
The [mixed object check](hosted/MIXED.md) links one O3 dependency under
baseline and O3 callers and tests which old objects are refused.
The [mode check](hosted/MODES.md) runs every approved combination of steps
and optimization options and refuses all others.
The [edit session check](hosted/SESSIONS.md) compares every build of a watched
project with a clean one, on a Mac and on ARM64 Linux.
The [edit latency measurement](latency/README.md) times one-line edits of a command-line
and an SQLite program until the new program has run, on both.
The [fault check](faults/README.md) shows whether the compiler, the proof or a
check at run time catches 14 toy faults, in Rattle and in Rust.
The [smoke probes](smoke/README.md) are another port's 35 test sources, compiled
and run at three levels, with a search for the reserved register X18.
The [feature checks](features/README.md) compare dispatch, generics, arithmetic and
other language features with rustc in baseline and O3, and keep the reasons that
both give for unsupported programs.
The [common set at two levels](levels/README.md) compares 469 of upstream's test
programs, built with the baseline and with O3, with what they do on x86-64 Linux.
[Upstream's whole program suite](suite/README.md) has a verdict for each of 978 tests
with the baseline, Quick and O3, with a cause for each failure and exclusion.
All Mac outputs remain unproved. See [the acceptance list](coverage.tsv)
and [scoped test evidence](evidence.tsv) for current coverage.

## Check the Mac tools

Run `python3 -B macos/doctor.py` from the repository root or
`rattle-mac --doctor` from a standalone installation. The command finds
Clang, the selected linker, the SDK and codesign. It assembles a small
ARM64 guest, verifies its signature and runs it twice. The installed
command also checks the compiler signature and all 21 library files against
the compiler handoff. No project, network or Docker daemon is required.
The probe checks local tools and linkage. It does not rebuild the compiler.

## First program

From the checkout root on Apple Silicon with macOS 15 or newer, Python 3 and
Xcode command line tools, use a local ARM64 Linux Docker image containing
[this fork's compiler](../ARM64.md#build-the-compiler-and-run-hello) on its PATH.

```sh
python3 macos/cross.py --image MY_IMAGE macos/hello.rt -o hello --run
```

Replace `MY_IMAGE` with the local image name. No image is published or pulled.
The build disables container networking. Supply `--compiler /path/in/image/rattle`
if the compiler is outside PATH. The tool mounts your project and the standard
library read only. Keep unrelated files out of the project directory.
The expected output is `Hello from ARM64`. Each build requires a new output path.

With a separate ARM64 Linux machine, run this from its copy of the checkout.

```sh
python3 macos/cross.py --compiler ./rattle/build/rattle macos/hello.rt -o hello.s
```

Transfer `hello.s` to the Mac. From the same source revision, run

```sh
python3 macos/cross.py hello.s -o hello --run
```

## Projects and checks

Use `macos/hello.crates` in place of the single source file for a project.
Each line gives a crate name, relative root and dependencies. Put dependencies
first and the application last. The wrapper supplies core and the library graph.
Use `python3 macos/cross.py --help` for the supported compiler modes.

Use `python3 macos/compare.py --help` for dual and triple execution and comparison
with Rust. Only use deterministic programs without side effects. Additional runs
repeat all effects. The tool checks stdout, stderr and exit status. It reports
disagreements even when two of three executions agree.

The following tests require no Linux compiler. The [runtime tests](../rattle/compiler/backend/aarch64/macos/)
need local socket binding. Pass `--offline` to that command to omit networking.

```sh
python3 -B macos/test_cross.py
python3 -B macos/test_compare.py
python3 rattle/compiler/backend/aarch64/macos/test-runtime.py
python3 macos/status.py
python3 macos/status.py --open
```

[Acceptance checks](coverage.tsv) cover both implemented and planned features.
The last command summarizes [recorded results](evidence.tsv). It does not execute
the tests. The cross-build tests check command construction and link an assembly
fixture, without claiming a fresh compiler bootstrap.

## Mach-O objects and LLVM linking

Starting with trusted assembly from `--target aarch64-macos`, these commands
use Clang's integrated assembler and LLVM's Darwin LLD. Apple's linker is not
called. You need the command line tools, a macOS SDK and either `ld64.lld`
on PATH or the stable Rust toolchain installed with rustup.

```sh
python3 -B macos/macho.py -c hello.s -o hello.o
python3 -B macos/macho.py hello.o -o hello
./hello
python3 -B macos/test_macho.py -v
```

Set `RATTLE_LLD` to an explicit path to ld64.lld or rust-lld. Set `SDKROOT`
to a macOS SDK if your LLD cannot parse the default SDK's libSystem.tbd.
With SDK 27's arm64e.x1 targets the driver prefers an installed 26 SDK from
Command Line Tools. The minimum system is macOS 15. LLD signs ad hoc and
codesign verifies the result. This does not confer a Developer ID signature.

The object contains one complete guest image. The driver preserves relative
segment offsets with zero padding, checks page protections and caps the guest
at 2 GiB including rounded data and BSS. It rejects over 16 MiB of padding
between segments. The large-image test touches the last byte of a static
zero-initialized array, without allocating a multi-gigabyte file.

[Branch reach](checks/REACH.md) has its own images. They follow `b`, `bl`,
`b.eq`, `cbz` and `tbz` to the last word each can encode and use the longer
form one word further.

```sh
python3 -B macos/test_reach.py -v
```

[Zero-length statics](checks/SECTIONS.md) have a check that each one keeps its
section in the object file and in the program of either linker.

```sh
python3 -B macos/test_sections.py -v
```

[Exports with the names of runtime imports](checks/COLLISIONS.md) are refused by
both links and by the build of a library, since the linkers give them the runtime's calls
without a warning.

```sh
python3 -B macos/test_collisions.py -v
```

## Local development

[Create a stateful example](live/README.md), replace the program on save,
try an edit against the same input and approve or undo it. Run the tests with
`python3 -B macos/test_live.py -v`. To compile the actual .rt example, set
`RATTLE_LIVE_NATIVE` to the bootstrap prefix. The
[build cache](bootstrap/README.md) is optional. It caches unproved baseline
artifacts only. Use `python3 -B macos/bootstrap/test_cache.py` for driver tests.

See also the [local MCP service](live/MCP.md) for comparing already staged
edits, and the [Darwin spawn and wait interface](darwin/README.md) for
assembly guests.

[Package or reinstall a native bootstrap](package/README.md) using an already
verified compiler and its matching handoff. This checkout includes the tools
for preparing a formula. It does not ship a compiler archive or a tap.

On macOS 15 the image driver defaults to LLD after the Apple-linked test
program was killed at launch on a 15.8.3 runner. Other versions default to
Apple's linker. Set `RATTLE_LINKER=lld` or `RATTLE_LINKER=apple` to select
one explicitly. This applies to programs built from source or from emitted
assembly and to the offline package.

## Compare linked functions

Link the same object files twice, first for Linux ARM64 and then with
`--target aarch64-macos`. Assemble the second output into a Mac executable.
List the ELF symbols first, then choose exact names to compare.

```sh
python3 -B macos/validate.py program.elf
python3 -B macos/validate.py program.elf program selected_function
python3 -B macos/test_validate.py
```

The check uses the actual `__RRO` anchor of the Mac image, which can move.
Names must resolve uniquely and the entire body must match. A function
containing an intentional system call rewrite is rejected as incomparable.
This checks selected instruction bytes only. It proves neither compiler
correctness nor equality of program behavior. The test links two ARM64
assembly fixtures and checks rejection of a single changed instruction.
It takes each function's place and size from the ELF symbols, so a wrong
symbol can shorten the comparison. [Flipping bits](../arm64-evidence/sensitivity/README.md)
shows what it notices and what it leaves out.

## A program as an app

[app](app/) wraps a program in a signed app bundle with its own identifier, version and icon.

## A program inside a C host

[embed](embed/) makes a static library of an ordinary program, which a C host calls for its status.

## Further checks

* [Install the Python integration](python/README.md) to load scalar functions
  or package a prelinked program in a self-contained wheel. Run
  `python3 -B macos/python/test_python.py -v` for install and isolation tests.
  Set `RATTLE_PY_NATIVE` to include real Rattle compilation.
* [Rebuild the bootstrap on a Mac](rebuild/README.md) with additional generated
  source inputs from Linux. This tests the smaller baseline compiler. It does
  not build the full CLI or its proof engine.
* [Compare full hosted generations](hosted/GENERATIONS.md) with a trusted
  native seed, generated inputs and a Rust host library. The comparison
  covers every crate of the full CLI, the signed CLI and a program built by each CLI.
  [See the measured results](hosted/generation-results.json), from 27 December 2026
  when the CLI had 214 crates. A stopped build can
  [resume](hosted/GENERATIONS.md#resume-a-stopped-build) from the crates that it finished.

* [Registers and stack of each call](frames/README.md) for 86 calls of the Mac
  runtime, with the depth of the host stack.
* [Exchange zlib streams with zlib 1.4](compression/README.md) at every level
  with the native programs of the zlib example.
* [Force four system calls to fail](replies/README.md) and compare each answer
  and every byte written with Linux's, also for counts above 2^31.
* [Compare the Mac layer's declarations](declarations/README.md) with the SDK:
  each supported call, its functions, layouts and constants.
* [Contend for a locked file](locking/README.md) with two compiled processes,
  on the Mac and on ARM64 Linux.
* [Use files, threads and memory](workload/README.md) in one process, once or
  for a longer time.
* [Repeat the library's concurrent programs](repeat/README.md) 100 times each, a
  few at once, and any failure again alone.
* [Print numbers with and without buffers](printing/README.md) and compare the
  bytes, the time of each write and the number of system calls with Rust's.
* [Render pictures](raytracer/README.md) with the native ray tracer example,
  compare them with an independent build's, and see what they take at each level.
* [Prove, build and run upstream's proved programs](proved/README.md), 384 of
  them, with a separate outcome for each step.
* [Try the WebAssembly example](web/README.md) using a small pure integer
  subset of Rust-dialect source.
* [Check native builds](checks/README.md) against clean, cached and watched
  results and Rust. [Inspect MIR and instructions](inspect/README.md) after
  a complete bootstrap rebuild.
* [Look up a native address or compare two traces](trace/README.md).
  The sample records explicit C markers and uses Apple debug information.
  Rattle function associations need a source name supplied by the user.
* [Run restricted trials and queue proof checks](trials/README.md). Live
  update commands outside this separate tool still require trusted programs.
* [Kill the live hosts](recovery/README.md) in every phase, on slow storage and
  with concurrent edits, and compare what is left with what they acknowledged.
* [Time the clicks during a swap](pauses/README.md), an undo and a restart, with
  10 to 20,000 keys.
* [Use the C and Rust callback bridge](ffi/README.md) with a static library
  or dylib. The worker runs in a separate process. The host can catch a Rust
  callback panic. No Rattle stack is unwound through a C function.

## Experimental checks

The [Darwin source bindings](darwin/BINDINGS.md) include a process extension
that requires a separate linker and a rebuilt compiler. The [native AnTT
checker](proofs/README.md) has its own build and negative controls. Replaying a
Linux ARM64 theorem still requires matching proof inputs from Linux. It does
not certify a Mac program.

## Recheck the recorded results

```sh
python3 -B macos/recheck.py --json /tmp/rattle-checks.json
```

Use `--checker /path/to/antt-core` to include the five [Boolean contract
checks](tutorial/RELAY.md) or add `--contracts-only` for just those checks.
The checker must come from a trusted native installation.

Add `--preview /path/to/rattle-arm64-macos15-preview.tar.gz` for 13
[standalone package](package/PREVIEW.md) and compiler checks. This runs
the installed native compiler and requires rustc for the dialect comparison.
It does not contact Homebrew or install anything globally.

Choose a new report path. Use `--offline` if local socket binding is unavailable.
The script runs the local Mac tests, prints the output and records test groups,
return codes, timings and digests. A missing test or detected skip fails its
group. Browser and publication checks are separate. See the [WebAssembly
workflow](../.github/workflows/wasm.yml) and the [published
walkthrough](walkthrough/README.md). The ledger is never updated automatically.
Use `python3 macos/status.py --json` for every criterion with its evidence
or null. Add `--require-complete` to return a nonzero exit code when any
criterion is outstanding. The checker rejects duplicate, malformed and
unknown evidence rows. Each result applies to the implementation and scope
in its row. In particular, LLVM subset tests do not imply a successful
general compiler bootstrap.

## Native experiments

* [Start a live score keeper](live/README.md#start-locally-without-a-compiler-bootstrap)
  on Apple Silicon using Python and the Xcode tools. The direct LLVM backend
  supports one pure u32 function in the Rust dialect.
* [Check a Boolean contract](contracts/README.md) using the native AnTT kernel
  on a restricted translation. It has a failing contract control and a receipt
  cache. It does not check the generated machine code.
* [Build Quick and O3 and compare stages](optimizer/README.md),
  [compare a function with LLVM O3](llvm/README.md) or
  [experiment with the hosted CLI](hosted/README.md). These require a
  successful native compiler rebuild. A complete source inventory alone
  cannot establish a working optimizer or verifier.
* [Lower one function's MIR to LLVM IR](llvm-mir/README.md), a small
  experiment. Nothing in it is proved.
* [Measure a shared workload](bench/README.md) with Rust and optionally Blood.
  Results are comparable only within one run using the same machine.

## Apple Silicon CI

The [runtime matrix](https://github.com/parasxos/rattle-arm64/actions/runs/52104023711)
passed on [macOS 15.8.3](https://github.com/parasxos/rattle-arm64/actions/runs/52104023711/job/161117123044)
and [macOS 26.7.3](https://github.com/parasxos/rattle-arm64/actions/runs/52104023711/job/161111397245)
using Apple M1 Virtual at revision `6be34ef5672ee29b6a8791091c2ee90c191ee3c5`.
Run the same checks from a checkout on each system with Xcode tools,
Python 3, stable Rust via rustup and a working macOS sandbox.

```sh
sh macos/ci.sh runtime "$(sw_vers -productVersion | cut -d. -f1)"
python3 -B macos/trials/test_trials.py --require-sandbox -v
sh macos/ci.sh
```

The jobs ran the full runtime suite including loopback network tests, the
strict sandbox denial test and 27 scripts for the compiler and Mac tools.
Optional cases requiring installed compilers, the AnTT checker or Homebrew
can skip in that last group. See [the evidence ledger](evidence.tsv) for
their separate checks. The [archive workflow](../.github/workflows/mac-prebuilt.yml)
tests the published compiler and invokes the Homebrew CLI.
