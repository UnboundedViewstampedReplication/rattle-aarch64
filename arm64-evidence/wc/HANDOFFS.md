# From the objects to the file on disk

This page follows one executable of a proved builder, baseline or O3, on AArch64 Linux, and, at the end, of
the Mac route. For which objects a Mac image has, see [Which objects, and which bytes](README.md#which-objects-and-which-bytes).

## What the builder proves

The builder is [verified](../../rattle/compiler/backend/aarch64/baseline_driver/verified/src/main.rt),
a filter from a file of MIR to an executable. Its claim is `Exits`
([Lib.antt](../../rattle/compiler/backend/aarch64/baseline_driver/verified/specs/Lib.antt)): with status
0 no call failed, the input ended, and `Built` holds of all the bytes that were read and all the bytes
that the write calls took as standard output. So the bytes handed to the disk interface are the bytes
that the theorem speaks of. `Built`
([Compiling.antt](../../rattle/compiler/backend/aarch64/baseline_driver/verified/specs/Compiling.antt)) gives
`IsBuiltFrom` ([Program.antt](../../rattle/compiler/backend/codegen/specs/Program.antt)): the executable
does only what its MIR allows, and keeps what was proved of that MIR.

`Built` also says which objects the bytes are linked from, in `holds_these`: `LinksThese` holds of the
output ([Pieces.antt](../../rattle/compiler/backend/codegen/specs/Internal/Pieces.antt)). It names exactly
four objects. That the first has the pieces' code is said one step before, by the contract of `executable`
([steps.rt](../../rattle/compiler/backend/aarch64/baseline_driver/src/steps.rt), and O3's in
[lib.rt](../../rattle/compiler/backend/aarch64/o3_driver/src/lib.rt)), with `LinksPieces`: it is too large a
type for `main`'s clause.

| Object | What it has | Where it is said |
| --- | --- | --- |
| The code, one object | The definitions that the pieces join, each from its crate's MIR | `AreJoined`, in `LinksPieces`: the contract of `executable`, not `Built` |
| The start object | The start code, overflow and panic, memory, threads, waits, signals, the calls to Linux and their settings | `IsRuntimeWith`, [Object.antt](../../rattle/compiler/backend/aarch64/runtime/specs/Object.antt) |
| The tables object | The tables' routines | `DefinesRuntime`, [Object.antt](../../rattle/compiler/backend/aarch64/tables/specs/Object.antt) |
| The byte routines | Copy, fill, compare and remainder | `HasByteRoutines`, [Definitions.antt](../../rattle/compiler/backend/codegen/specs/Internal/Definitions.antt) |

The last three are `IsRuntimeList`, a list of exactly three. `LinksThese.loads` says that the loaded
file holds the definitions of these four objects, apart from each other. Where the references of a large
executable can't reach, the linker adds branch islands; `as_linked` stands for the objects with them.

Limits: the statement does not say which piece came from which crate (`IsBuiltFrom` speaks of the
whole program), and it says what the loaded file holds, not that it holds nothing else.

## Detecting a changed byte

On AArch64 Linux with Bazel, from the root of a checkout:

    arm64-evidence/wc/handoffs.sh

It builds `cat` from its file of MIR with the proved builder (`DRIVER=path` uses one that is built
already). It shows that a changed byte of the MIR is refused, at 502 places spread over the file: the
file ends with a checksum, which the reader's contract includes. With the checksum set anew, a change
can be accepted and give another executable. It also shows that a changed executable differs from a
second build, and that Linux runs a file with a byte changed near its end. It is a test, not a proof.

The verdict of the builder is of its source at the version that was checked. A later change of that source
has to be checked again; this script builds or takes a driver and does not check its verdict.

So the builder notices accidents in its input, and what it can't build, but not a file that was changed on
purpose. Which MIR was read, and whether the file on disk is still what was written, has to be checked
against a hash or a second build from outside.
[cat's check](../../rattle/compiler/backend/aarch64/proofs/cat/README.md) does that for one program.

## Handoffs that nothing checks

| Handoff | What is trusted | What a check of one file covers |
| --- | --- | --- |
| Source to file of MIR | The compiler's verdict writes the MIR that it verified | Nothing here; a hash pins which MIR was read |
| File of MIR to the builder's standard input | The shell and Linux | `Built` is about the bytes that were read, whatever they are |
| The builder's own machine code | The ordinary compiler wrote it | Nothing |
| The write call to the disk, and reading it back | Linux, the file system and the disk | Comparing with a second build, before running |
| The printed verdict, to the person who reads it | The build tool, its cache and the terminal | Nothing: build it again with the cache off |
| Mac: image to assembly text (the writer) | [macos.rt](../../rattle/compiler/cli/src/macos.rt) | `holds.py` compares the executable's words, data and entry with the image |
| Mac: assembly to Mach-O (the converter and linker of Apple) | Apple's tools | The same comparison, on the file read back from disk |
| Mac: code signature | Apple's tool and kernel | Nothing: the signature is not compared |
| Mac: loader | dyld, the kernel and the host's runtime | Only the entry pointer's place; rebasing is trusted |
