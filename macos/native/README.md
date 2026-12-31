# Native single-file builds

On Apple Silicon with macOS 26 or newer, use the installed kit on one
standalone Rattle source file. Pick an unused output path. Use `--run`
only with trusted code. The program inherits its caller's working directory
and standard streams. Arguments after `--` go to the program.

```sh
"$PREFIX/bin/rattle-native" hello.rt -o hello --run
printf '42\n' | "$PREFIX/bin/rattle-native" score.rt -o game --run -- win
```

The example inputs are [hello.rt](../hello.rt) and
[live/main.rt](../live/main.rt), copied as `score.rt`. The latter prints
`52`. The driver compiles the input where it is, so `mod name;` finds `name.rt` beside
it, and writes into a private build directory. It uses the kit's adjacent `bin/rattle-bootstrap` and `lib/` to
compile a baseline object and link it with the seven standard crates.
The compiler is the only program the driver invokes before an optional run.
There is no Python, shell, SDK, external assembler, external linker or
external code signing command in a user build.

## Stubs near a segment boundary

Each system call gets a stub of 40 bytes. All stubs follow the code if they end
before the writable segment. Otherwise all of them go to an executable segment
of their own, `__RSTUBS` here and the section `__TEXT,__rat_stubs` in the
assembly of [macos.rt](../../rattle/compiler/cli/src/macos.rt).

```sh
python3 -B macos/native/boundary.py "$PREFIX"
```

This builds both writers from the checkout with the kit's compiler, then makes,
verifies and runs programs whose code ends 0 to 96 bytes before the boundary,
and two that need more than a page of stubs. Code that reaches into the
variables is refused. Add `--writer-source OLD.rt` to see an older writer
refuse. The guests are built by the script, not compiled from Rattle, and no
theorem covers them.

## Thread locals

```sh
python3 -B macos/native/tls.py "$PREFIX"
```

[tls.rt](tls.rt) has 4,096 or 8,192 bytes of thread locals and uses them on two
threads. Both sizes exit with 7 through macos.rt and through the native linker.
Neither writer has a size limit for thread locals, so there is no fallback to
report: the main thread's copy is part of the image's writable segment, and
the runtime maps each other thread's with its stack. This is a run of unproved
baseline builds, and the theorem about the written file (below) says nothing of thread locals.

## A compiler's image

`rattle-native --compiler-image IMAGE.elf -o OUTPUT` is `--image` with four times
the size limit, for [a compiler built from sources](../from-antt/README.md).

## Projects

A `.crates` project also links without Apple's tools, at the baseline level.
Python drives it, the compiler writes its executable and `rattle-native
--image` makes the Mac program. `--apple-link` selects the earlier path.

```sh
python3 -B macos/native/project.py "$PREFIX"
```

This builds the [two crates](project/app.crates) with a renamed kit inside a
sandbox that starts only the kit's programs and Python, verifies the signature
and runs the program. A dependency that the manifest lacks is refused. Needs
`sandbox-exec`.

## O3 executables

```sh
python3 -B macos/native/optimized.py "$PREFIX"
```

This compiles the crates of the [mixed object example](../hosted/MIXED.md) at
O3, as one whole program and crate by crate, and self-links both with `--image`.
Each program is verified and gives rustc's answers on 17 inputs, as does a
control that Apple's linker made of the same executable. A link without a
library object is refused by the compiler, and an executable whose entry is in
no function by the native linker. It needs a kit with the hosted compiler,
rustc and the Xcode command line tools. The builds are unproved, and the
inputs finite.

## Builds without C

```sh
python3 -B macos/native/noc.py "$PREFIX"
```

The project builder compiles [hello.rt](../hello.rt) with the standard library
and links it with `rattle-native --image`, in a moved kit that has no C or
assembly source and cannot start a compiler. `--record FILE` writes the writer
and the SHA-256 of what it was given: the compiler's executable image, which
came from the source and seven library objects. Without the kit's linker the
builder says that it falls back to Apple's tools.

The program still needs the Darwin runtime for its system calls. It is inside
the linker, made from `shim.c` and `gate.s` when the kit was built, so a user
build compiles and adds neither. Object files and mixed C or Rust builds do not
go through this path. `--quick` still uses Apple's tools, since it writes
assembly.

## A proved program without Apple's tools

```sh
python3 -B macos/native/proved.py "$HOSTED_PREFIX"
```

`rattle-mac --prove` in a kit that has the linker runs the verdict, writes its
MIR, then runs the same verdict again without `--mir`, so the compiler writes its
own AArch64 executable with the baseline generator. `rattle-native --image` links
that. `--record FILE` names the compiler, linker, verdict MIR, executable image
and project sources by SHA-256. The check builds [a printing project](proved) with
the standard library, in a kit with no C or assembly source that cannot start a
compiler. It refuses the project with a changed proof, and removes the linker to
see the fallback named. A first run proves the whole standard library.

The theorem is about the MIR only. No step reads the MIR file back: the second
verdict compiles from the same theorems. The C runtime is inside the linker,
compiled when the kit was built. Foreign code, mixed builds and object-only
builds are not covered here. Measured on macOS 27.3, M2 Max.

## A checked Quick build

```sh
python3 -B macos/native/checked.py "$HOSTED_PREFIX"
```

`rattle-mac --prove --quick` in a kit that has the linker runs the verdict first
and writes its MIR. The same verdict then runs without `--mir`, with every crate's
hints and with no level flag, so it compiles with the normal Quick generator and
its default specialization fuel. As in every dev verdict, the library's code is
also optimized. The report and `--record` name what got less and say what is
covered: no theorem on this branch covers these Quick objects. What is proved
about [specialized Quick objects](../../rattle/compiler/backend/aarch64/proofs/specialized/README.md)
is about the Linux specialized driver, not this build. `--no-fallback`
publishes nothing if anything got less.

The check builds [the printing project](proved), names a function that Quick
declines and refuses it with `--no-fallback`, and refuses an `extern` function and
a changed proof. The theorem is about the MIR only. A first run proves the whole
standard library. Measured on macOS 27.3, M2 Max.

## Verified projects with no fallback

```sh
python3 -B macos/native/strict.py "$HOSTED_PREFIX"
```

An arithmetic project and a threaded one ([strict](strict)) are each proved, built at baseline and at O3 with
`--no-fallback`, and run. Both builds' records name no fallback, and both programs print the same total and end
with the same status. A third project has a recursive function that asks always to be inlined. O3 keeps the
call and says so, and `--no-fallback` refuses it and publishes nothing. These are runs of two programs, not a
claim that O3 declines nothing else. The theorem is about the MIR only. A first run proves the whole standard
library. Passed on macOS 27.3, M2 Max.

## A link without Apple's tools, in the compiler

```sh
python3 -B macos/native/writer.py "$HOSTED_PREFIX"
```

`link` and `build` with `--target aarch64-macos --macos-runtime FILE` write a
finished executable, laid out and signed ad hoc by the
[writer](../../rattle/compiler/backend/aarch64/macos/writer/src/lib.rt) in
Rattle. Without the option they write assembly, as before. `FILE` is the
runtime template, which clang prelinked from the runtime's C and assembly
beforehand: it is an input, and the compiler starts no tool. The check links
[hello.rt](../hello.rt) twice with an empty search path, wants equal bytes,
equal to what `rattle-native` writes from the same image, verifies the file
with `codesign`, runs it, and wants `codesign` to refuse it with one byte
changed. A program with C functions is refused. Measured on macOS 27.3,
M2 Max.

## What is proved of the written file

Before this writer returns a file, a reader in the same crate reads it back
beside the image and refuses it unless it is right. It is proved that a file
which the reader accepts carries the image:
[`IsMacFile`](../../rattle/compiler/backend/aarch64/macos/writer/specs/MacFile.antt).

- Our model of the Mac loader takes the file. It maps the program's three
  segments one after another: read only, executable, writable.
- Their bytes are the image's, and zero where the image has none. The
  exceptions are the listed system calls and the rest of the executable segment
  after the code, where stubs may be.
- Each listed system call is a branch to a stub of ten given words, and that
  stub is in a segment that may run.
- No system call inside a function of the image's symbol table is missing from
  the list. Words outside every function count as data.

Not claimed: what macOS and dyld do with the file, that the address which every
stub calls is the runtime's gate, the runtime's own code and data, the entry
point, and the signature.

`rattle-native` is a separate writer, in C, and nothing is proved of it. It
runs the same reader, `rattle-mac-check`, on each file that it wrote from a
user's program, and publishes nothing that the reader refuses. The reader's
proof is about its source: the program in the kit is built from that source
without a proof run. Kits up to 0.4.1 don't have it. A compiler's own image, a
hosted compiler and a file that Apple's linker wrote are not checked, and the
build says so.

The proof is `bazel test //compiler/backend/aarch64/macos/writer:macho_writer_test`.

## Written on Linux, run on a Mac

```sh
python3 -B macos/native/from-linux.py template TEMPLATE                  # on the Mac
python3 -B macos/native/from-linux.py emit COMPILER LIBRARY TEMPLATE OUT # on ARM64 Linux
python3 -B macos/native/from-linux.py check OUT "$HOSTED_PREFIX" TEMPLATE # on the Mac
```

`emit` links [hello.rt](../hello.rt) twice with the same option as above, on Linux, with an empty search path.
`check` wants a position independent ARM64 executable with its load commands and signature, `codesign` to verify
it and to refuse it with one byte changed, the program to run, and its bytes to equal the Mac's own link. No
Apple tool runs on Linux, but the template is an input there, made once
on a Mac with clang and Apple's linker. The record has its hash and one of the sources, and `check` links its own
copy from that template and the same sources. It is an unproved build of one program.

## What is reported about a checked O3 build

```sh
python3 -B macos/native/reported.py "$HOSTED_PREFIX" --retrying RATTLE_HOST_1 --without RATTLE_HOST_2
```

`rattle-mac --prove --o3 --record FILE` writes, for the try that succeeded, the
hashes of the checked MIR, the image, the writer and the executable, the tries
before it, and the functions of the image that start a thread, read from its
branches to the runtime's thread routine. `report.py FILE EXECUTABLE` names
[`mac_fair_built_beside`](../../rattle/compiler/backend/aarch64/proofs/refinement/macquick/specs/BuiltBeside.antt)
for an executable only if:

- its bytes are those that the successful try wrote,
- the verdict had exactly `-O3 --whole-program`,
- that try wrote a transformed MIR,
- no thread starts and no foreign object is linked.

Otherwise it says why the program isn't covered. The theorem takes `HasForm`,
which the source of the compiler's `build` states of a successful optimizing
build, whatever copies it made: the compiled form, and that the compiled program
stands for the one that the MIR optimizer was given. The record
doesn't count the copies. Measured with a compiler with one note added, built
with `--unproved`: one in `hello`, one in the check's eligible program, four in
`hostcompare/threads.rt`.

No run checks the rest, and the report says so: that the program the MIR
optimizer was given is closed and plain, and safe in this launch; that the host suits it and has no
vDSO file; that the kernel loads and starts the file as `MacLaunch` says, though
the theorem's image is the ELF image and the file is Mach-O; and that the passes
before the optimizer keep the program's meaning on a Mac, which is proved only
for Linux's loader. It also trusts that the kit's compiler is that source.

The check builds an eligible program, a threaded one and, beside the checked
route, one that links a C object; all run. A second build of the eligible
program with one word of its image changed gets no claim. The record also names
the MIR that the successful try's code generator was given, which `rattle-host
verdict --transformed FILE` writes. Without that option every output is the same.
The check needs a kit whose compiler has it, so one built from this source.

No program is known to make O3 retry, so the check takes two more compilers,
`--retrying` and `--without`. Each is the kit's compiler with the same version
text and one line of `compiler/backend/aarch64/build/src/lib.rt` replaced. For
`--retrying`, the `match run_stages(...)` line of the retry loop becomes what
`rattle/tests/o3_retries/injected.py` puts there with a count of 1. For
`--without`, this line follows `let (mut retries, mut notes, mut outgrown) = ...`:

```rust
let _ = config.give_up(&BuildError::Link(link::Error::Undefined(base::Name::new("injected"))));
```

Each builds from the start in its own copy of the kit, since one build of the
compiler can't read another's proof files. A first run proves the standard
library three times.

Limits: the retry is injected, a link failure that gives up emptying unused
statics. The theorem of the verdict is about the MIR only. Measured on macOS
27.3, M2 Max.

## A receipt for one build

```sh
python3 -B macos/native/receipt.py "$HOSTED_PREFIX" [--cache DIR]
python3 -B macos/native/report.py FILE EXECUTABLE --mir MIR
```

`rattle-mac --prove --record FILE --keep-mir MIR`, with or without `--o3`, keeps the MIR that the verdict
accepted beside the record. The record ties its hash to the compiler's revision, which the kit names, the
way the code was generated and the executable. `report.py` refuses the record with any other MIR or
executable, and names the steps after the MIR that no theorem in the record covers. The check does this at
both levels, with the accepted MIR of another program and a changed executable as controls. The record
isn't signed: it finds a file that was exchanged, not one exchanged together with the record.

## Linker scope

`rattle-native --image IMAGE.elf -o OUTPUT` links an image that a compiler's
`link --unproved` or `build --unproved` wrote, at any optimization level.

The compiler emits its own AArch64 position-independent image using
`link --unproved`. The native linker reads that private intermediate, copies
the three loadable regions, translates system calls inside function symbols
and preserves embedded data between functions. Gate conventions follow
[macos.rt](../../rattle/compiler/cli/src/macos.rt). The linker lays out
read-only data, executable code and writable data in separate Mach-O
segments, reserves zero-filled memory virtually and relocates the runtime's
link-edit tables. It creates a new UUID and ad hoc SHA-256 CodeDirectory
for each output. This supplies local execution signatures. No Developer ID
or notarization is involved.

This path supports the kit's Rattle layout only. A source or intermediate
can be at most 64 MiB, the initialized guest must fit in 64 MiB and the
guest including static data must occupy less than 1 GiB. Unsupported image
layouts and code that reaches into the writable segment fail before publication.
The output filesystem must support hard links. For nearby modules or
`.crates` projects use the project builder, which calls this linker. No theorem covers the runtime, or the program as macOS
runs it. What is proved of the file is in [What is proved of the written file](#what-is-proved-of-the-written-file).

## Kit producer and replay

From the repository root, prepare a matching bootstrap prefix with
`bin/rattle-bootstrap` and `lib/`. The producer needs Apple developer
tools to compile the native driver and embed the unsigned first-party
runtime once. The build adds only `bin/rattle-native` and refuses to replace
an existing driver.

```sh
sh macos/native/build.sh "$PREFIX"
sh macos/native/test.sh "$PREFIX"
```

The replay uses an empty search path during user builds, compares repeated
outputs, runs both programs, verifies error handling and separately checks
the signatures and deployment targets with Apple tools. The deployment
target records the intended minimum and does not by itself establish
execution on that release.

## What is reported about a checked Quick build

```sh
python3 -B macos/native/reported_quick.py "$HOSTED_PREFIX" --retrying RATTLE_HOST_1 --without RATTLE_HOST_2
```

For `rattle-mac --prove --quick --record FILE`, `report.py` gives the MIR check
and the cover of the loaded program as two lines. The first is the verdict's, about
the MIR under the ARM64 Linux model. The second names `mac_follows_quick` only if
the bytes are the successful try's, no thread starts, no foreign object is linked,
and the verdict had its level's own settings. Even then it is named with its
condition, that the bytes have a `HasQuickForm`, which no driver proves: it is not a
statement that this program is covered. A report can't see the other premises
either ([all of them](../../rattle/compiler/backend/aarch64/proofs/refinement/macquick/README.md)):
a safe source as written, one thread, the modeled launch and no vDSO file.

Trusted between the driver's message and the written bytes: that the compiler's
image and transformed MIR are of one try, that `rattle-native` writes the image as
the executable, that no file changes after the driver hashes it, and that the objects, instances
and link of the successful try are what `HasQuickForm` asks for.

Limits: threads are read from the image's branches to the runtime's thread
routine. A foreign object is known only when it is named with `--object`; other
bytes than the record's get no claim anyway. The retry is injected. A retried Quick build leaves
the library unoptimized and writes no transformed MIR, so it is bound by its image
and never reported as covered.
