# Exports with the names of runtime imports

The [Mac runtime](../../rattle/compiler/backend/aarch64/macos/README.md) calls
about 120 functions of libSystem by name. If the program's image defines a
symbol with one of these names, the linker gives it the runtime's calls. Apple's
ld-27200 and LLD 21.1.8 both do so without a warning. With an own `_calloc` that
returns 0, a program ended with 125 before it began.

Both links of a program now refuse such an image before they call the linker,
and leave nothing behind. So does [the build of a library](../library/README.md),
static or dynamic. They read the names from the runtime's object files, so the
list can't get out of date. For a macOS older than the SDK, the linker also adds
Clang's own test of the version, whose 11 imports count too.

These checks need Apple Silicon, the Xcode command line tools and LLD, and the
last two also a kit with the hosted compiler.

```sh
python3 -B macos/test_collisions.py -v
python3 -B macos/checks/collisions.py "$KIT/bin/rattle-host" --library "$KIT/share/rattle/library"
python3 -B macos/manifest/check.py "$KIT" collisions
```

## Handwritten images

[test_collisions.py](../test_collisions.py) runs every case with both linkers.

| The image defines | Result |
| --- | --- |
| Every name that the linked runtime imports | Refused, and the message lists each one |
| `_getpid` or `_write` as a global, hidden, weak, common or absolute symbol | Refused |
| `_main`, `_rat_gate` or `_rat_linux_call` | Refused by the linker as a duplicate |
| `_getpid` and `_write` without exporting them | Runs, and the runtime keeps libSystem's |
| Other names, such as `_getpid2` and libSystem's `_getpgid` | Runs, and its export gives the right answer |

Without the check, the same `_getpid` links and the program gets its answer
instead of its process number.

## Handwritten libraries

A library's exports do reach the linker by their names. The same file builds a
static and a dynamic library in three kinds: plain, with `--contain` and with
`--explicit-start`. A C program calls each.

| The library exports | Result |
| --- | --- |
| Every name that its linked runtime imports | Refused, and the message lists each one |
| `rat_gate`, `rat_adopt`, or a function that the build adds for the host | Refused. The linker would let a static library's own `rat_adopt` replace the runtime's |
| The other names above | Both libraries work, and their export gives the right answer |

Without the check, both libraries take their own `getpid` for the system's.

## Rattle programs

Nothing has to be refused here. For a program with a `main`, the
[Mac writer](../../rattle/compiler/cli/src/macos.rt) puts everything into the
image and names only `_rat_image` and `_rat_entry`, so an export of Rattle code
can't meet the runtime's names.

[collisions.py](collisions.py) checks that. It adds an `extern "C"` export for
each imported name to [collisions.rs](collisions.rs), builds that with Baseline,
Quick and O3, links each with both linkers, and builds it with `rattle-native`.
The program calls all its exports, while the runtime writes, reads and removes a
file, starts a thread and prints. Its imports have to be those of a program
without exports.

All seven programs ran right on 2026-12-27 on an M2 Max with macOS 27.3 and the
published hosted compiler, each with 125 such exports.

## Libraries for C and Rust

[The direct LLVM library](../ffi/llvm/README.md) accepts only Rattle exports that
start with `rat_`, and only the declared functions from the C file. The Rust file
could export any name. One called `write` or `getpid` got the calls of Rust's
std, again without a warning from the linker. The build now refuses a name that
std takes from the system. The [tests](../ffi/llvm/test_llvm_ffi.py) try every
import of the library as a Rattle export, and call an unrelated export of a
library whose Rust file has a C name of its own.

## Programs with C and Rust

[The manifest build](../manifest/README.md) refuses a compiled Rattle export
named `write` at baseline and O3, and C calls an unrelated one. It also refuses
a C or Rust function that takes a name of the runtime's. These and the
handwritten cases passed on 2026-12-28 on an M2 Max with macOS 27.3.

## Limits

* The libraries above are handwritten in the form that the Mac writer gives
  them. None compiled from Rattle was tried with a colliding name.
* A host links a static library by itself. A function of the host's own that
  has a name of the runtime's gets the library's calls, and no check sees it.
* An export of a static library that has the name of a libSystem function which
  the runtime leaves alone replaces it in the host, as in any static library.
* [The hosted compiler's own link](../hosted/README.md) has a third copy of the
  link command, without this check. It takes no program from a user.
* A name that only libSystem uses inside itself is not refused. Its calls don't
  go through the program's symbols.
