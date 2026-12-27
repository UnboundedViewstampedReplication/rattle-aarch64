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

## Limits of the WebAssembly back end

It refuses, by name, threads, coroutines, C functions, fused multiply-add,
SHA-256 operations and system calls that the host doesn't have. A `dev`
overflow or index check is part of the program's MIR, so it panics as natively;
undefined behavior has no defined result here either. Addresses stay 64-bit
values and are cut to 32 bits on access. The host keeps files in memory.
