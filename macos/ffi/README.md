# C and Rust callback bridge

A C or Rust host can call a trusted worker through a static library or a dylib.
Each call starts a separate Apple Silicon process. A worker can request up to
64 callbacks on the host's calling thread. Only integer values cross the
process boundary. Function pointers and private callback state stay in the host.

This is a process protocol. The exported C symbol belongs to the bridge. The
Rattle compiler's hosted foreign interface expects a Linux executable, while
the [Mac writer](../../rattle/compiler/cli/src/macos.rt) takes a freestanding
image. These examples use ordinary Rattle input and output and the existing
Mac gate. The host and worker must both be trusted. There is no sandbox or
proof of the Mac programs.

## Build and test

Use an Apple Silicon Mac with Xcode command line tools, Python 3 and Cargo
with Rust 1.82 or newer. From the repository root, run the transport tests
without a compiler.

```sh
python3 -B macos/ffi/test.py
```

The default guest is [hand-written ARM64 assembly](fixture.s). It exercises
the Mac gate. No Rattle code is compiled by the default test. The tests link
a C host statically and load the dylib with dlopen. They resolve a local
Cargo dependency offline, use generated Rust bindings with both library
formats, and inspect the resulting binaries with otool. A separate C fixture
exercises malformed messages, crashes, timeouts and recovery.

To test the [Rattle example](guest/main.rt), use this repository's
[native bootstrap](../bootstrap/README.md).

```sh
python3 -B macos/ffi/test.py --native "$HOME/rattle-native"
```

Alternatively, compile guest/main.rt to Mac assembly with the
[Linux ARM64 compiler](../cross.py), transfer the assembly and run the test
on the Mac.

```sh
python3 -B macos/cross.py --compiler ./rattle/build/rattle macos/ffi/guest/main.rt -o example.s
# On the Mac
python3 -B macos/ffi/test.py --assembly example.s
```

For your own compatible guest the builder accepts a trusted assembly file
or a Rattle project with `--native PREFIX`. Choose a new output directory.

```sh
python3 -B macos/ffi/build.py example.s -o bridge
xcrun clang -I bridge macos/ffi/examples/host.c bridge/librattleffi.a -o host
./host "$PWD/bridge/guest"
RATTLE_FFI="$PWD/bridge" RATTLE_LINK=dylib cargo run --offline \\
  --manifest-path macos/ffi/examples/host/Cargo.toml -- "$PWD/bridge/guest"
```

The build produces `guest`, `rattle.h`, `rattle.rs`, `librattleffi.a` and
`librattleffi.dylib`. The two example hosts expect a guest that asks the host
to double the input plus one, then adds two to the reply. Input 19 gives 42.
The [binding generator](bindings.py) describes this fixed ABI. It does not
infer types from arbitrary Rattle or Rust files.

## Protocol and errors

`rat_call_u64` takes an absolute worker path, one u64, a callback and its
opaque context, a positive timeout in milliseconds up to INT_MAX, and a
writable result pointer. The callback receives the context, a u64 and a
writable output pointer. It writes one u64 and returns zero on success.
It must return normally and must not unwind across C. A null callback is
permitted for workers that never request one.

The worker reads eight little-endian bytes on standard input. Each response
on standard output consists of two little-endian u64 values, tag and value.

| Tag | Meaning |
| --- | --- |
| 1 | Call the host with the value and read one u64 reply |
| 0 | Finish with this value and exit zero |

No diagnostic text belongs on stdout. The worker's stderr goes to /dev/null.
The host accepts the result only when the worker exits successfully.

| Return | Meaning |
| --- | --- |
| 0 | Success and the output has been written |
| 1 through 255 | Worker exit code |
| 256 plus signal number | Worker terminated by a Darwin signal |
| -1 through -6 | Invalid argument, spawn failure, protocol failure, timeout, callback failure or system error, respectively |

The timeout covers communication and waiting for the direct child. It
cannot preempt the host callback or a blocked system launch. The worker
must not fork descendants. The host must allow this library to reap its
own children. Keep all C pointers valid until the call returns.

The generated safe Rust adapter catches an unwinding callback panic and
returns a callback failure. To avoid a second panic from a user-defined
destructor, the adapter forgets that panic payload. Rust `panic=abort` still
terminates the host. A fatal guest signal ends its process, and the host
cannot distinguish a panic from another cause of that signal.
