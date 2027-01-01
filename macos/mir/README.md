# Back ends that read the compiler's MIR

The installed compiler writes a program's MIR with `rattle-host mir`. These
files read it, specialize generic code from `main` (or from the functions that
you name), and lay out each type as the native back end does. Two back ends
share that typed program.

| File | What it does |
|---|---|
| [read.mjs](read.mjs) | decodes MIR files |
| [layout.mjs](layout.mjs) | concrete types and their layouts |
| [program.mjs](program.mjs) | the specialized, typed program |
| [wasm.mjs](wasm.mjs), [host.mjs](host.mjs) | a WebAssembly module, and what it runs on |
| [cfg.mjs](cfg.mjs) | a function's body as basic blocks |
| [llvm.mjs](llvm.mjs), [runtime.c](runtime.c), [native.mjs](native.mjs) | LLVM IR, what it links with on a Mac, and the build |
| [build.mjs](build.mjs) | gets the MIR of a program and of the standard library |

This is plain Node 20 with no packages, and everything but `build.mjs` also
runs in a browser. No proof covers these back ends. Set `RATTLE_KIT` to the
installed compiler's folder.

```sh
node macos/mir/rattle-wasm.mjs program.rt -o program.wasm --run
```

## Integers and branches

```sh
node macos/mir/test-scalars.mjs
```

It calls eight functions of [fixtures/integers.rt](fixtures/integers.rt) on 81
pairs of inputs, in Node and in a headless Chrome, and compares each result
with the native program's. Then it changes one line and expects mismatches, and
expects threads to be refused. This is a test of these cases, not a proof.

## Memory and streams

```sh
node macos/mir/test-memory.mjs
```

A module imports only what [host.mjs](host.mjs) gives it: fresh zeroed pages up
to a limit (1 GiB unless the caller says less), 128-bit arithmetic, and a few
system calls on in-memory streams and files. The test runs
[fixtures/streams.rt](fixtures/streams.rt) and compares its output with the
native program's, checks the allocator's bounds, stops the same module with a
24 MiB limit, and offers it a module with an unknown import, which the host
refuses by name. This is a test, not a proof.

## An application with files

```sh
node macos/mir/test-application.mjs
```

[fixtures/files.rt](fixtures/files.rt) reads a file, builds its result on the
heap, writes another file and reads it back. Its status, output and written file
match the native program's in Node and in a headless Chrome, with the files kept
in memory. Three programs have to be refused at build, each by name: a call of a
C function, a thread, and a socket. This is a test, not a proof.

## The compiler's test programs

```sh
python3 macos/mir/programs.py
```

It builds every `program_test` of `rattle/tests/programs` and
`rattle/tests/first_programs` that links no C or Rust library (144 programs)
into a module, runs it in Node, and compares status and output with what the
BUILD file declares. On macOS 27.3 with compiler 0.3.2: 109 match, none gives a
wrong answer, and 35 are refused when they're built, 29 for threads (one of
them also waits for a signal) and 6 for system calls that the host doesn't
have. The programs that are written for an x86-64 processor level are built as
any other. A match is a test result, not a proof, and the signal is never sent.

## Limits of the WebAssembly back end

It refuses, by name, threads, C functions,
SHA-256 operations and system calls that the host doesn't have. A `dev`
overflow or index check is part of the program's MIR, so it panics as natively;
undefined behavior has no defined result here either. Addresses stay 64-bit
values and are cut to 32 bits on access. The host keeps files in memory.

## The LLVM back end

It needs an LLVM with `clang` and `opt` (set `LLVM_BIN`; the default is
Homebrew's). It writes textual IR for an AArch64 Mac, and it covers no proof:
LLVM is outside every theorem here.

```sh
node macos/mir/rattle-llvm.mjs program.rt -o program
```

### A typed function, read back

```sh
node macos/mir/test-llvm-read.mjs
```

It lowers `mix` of [fixtures/arithmetic.rt](fixtures/arithmetic.rt), lets LLVM
parse, check and print the IR again, and compares the result type, the
parameters and each block's successors with the MIR's. A type that is missing
from the MIR files is refused.

### Branches and direct calls

```sh
node macos/mir/test-llvm-calls.mjs
```

[fixtures/branches.rt](fixtures/branches.rt) has a function with a conditional
that calls another. On 49 pairs of inputs the LLVM build prints what the native
compiler's does. A changed condition prints something else, and a call of a C
function, of `spawn` or of a socket is refused by name. This is a test of these
inputs, not a proof.

### Aggregates and memory

```sh
node macos/mir/test-llvm-memory.mjs
```

[fixtures/aggregates.rt](fixtures/aggregates.rt) reads a struct's field, changes
structs through a mutable slice and returns a struct. The sizes, alignments and
field offsets that the native build prints are the ones this back end computes,
and the whole output is the same. A wider slice changes two lines of it. This is
a test of one program, not a proof.

### A whole program with the standard library

```sh
node macos/mir/test-llvm-program.mjs
python3 macos/mir/programs.py --llvm
```

The first builds [fixtures/generics.rt](fixtures/generics.rt), with a generic
function at two types, trait calls, `Vec`, `BTreeMap`, `String` and formatting,
and compares it with the native build. The second runs the compiler's 144 test
programs through LLVM: 109 match, none is wrong, and 35 are refused by name (29
with threads, 6 with system calls that runtime.c lacks). Measured on macOS 27.3
with compiler 0.3.2 and Homebrew LLVM 23. These are tests, not a proof.

### A checked program at -O3

```sh
node macos/mir/test-llvm-checked.mjs
python3 macos/mir/checked.py project.crates -o program
```

[checked.py](checked.py) proves a project with the installed compiler and hands
the MIR that the verdict accepted, as bytes, to LLVM at -O3. No source is read
again. The test proves the two crates of [fixtures/checked](fixtures/checked),
compares the result with the baseline build, then makes the library's contract
false: the checker refuses, `clang` isn't run and no file is written. The
theorem is about the MIR. This back end, LLVM, clang and runtime.c are outside
it. The first proof of the library takes minutes; later ones use the cache.

## The compiler in a browser

```sh
node macos/mir/test-browser-compiler.mjs
```

The compiler's front end ([front/main.rt](front/main.rt), its `interface` and
`mir` steps, on one thread) is compiled by the installed compiler to MIR and by
this back end to a 21 MB WebAssembly module. That module makes the standard
library's interfaces and MIR once. A page then checks a source text, writes
its module with compile.mjs and runs it in a worker: nothing is compiled by a
server, and nothing is proved. The test writes a text with a random number in
it, and in Node and a headless Chrome its traits, enum and ordered map print
what the native build prints. A type error is the compiler's own message.

Limits: the build takes about 12 minutes on a loaded M2 Max, mostly the library.
The table code's listings, which only machine code needs, are left empty. A
thread or a system call that the host lacks stops the front end when it is
reached, instead of refusing the build. Macros that need a build system's
generated sources aren't covered.

To use the page, build a folder once and serve it:
`front/page.html`, the `.mjs` files here and in `front/`, and `front.wasm` with
the library's files under `front/assets/`.

### Refusals and faults

```sh
node macos/mir/test-browser-examples.mjs
```

The 14 programs of [fixtures/examples](fixtures/examples) run in the page's
compiler in a headless Chrome. The ten that run end with the native build's
status and output: arithmetic, generics, empty and given input, deep recursion
(3,000 calls) and a deep expression, and the faults of arithmetic, index,
division and the stack. A type error, a move error and a missing `unsafe` block
are the compiler's messages, with no status, and a thread is refused by the
module's writer. The browser's call stack is smaller than a process's, so a
recursion that a Mac allows can overflow sooner here.

### Stopping and starting again

```sh
node macos/mir/test-browser-page.mjs
```

The page itself, in a view 360 pixels wide, in headless Chrome and Firefox,
each with a new profile (set `CHROME` or `FIREFOX` for other places). The
server's log shows nothing of the compiler fetched before the first run and
each of its 22 files fetched once over two runs. An endless loop is stopped
after its first output, a changed text then runs alone, and nothing scrolls
sideways. Safari isn't covered.
