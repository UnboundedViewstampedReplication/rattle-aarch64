# A static library for C and Rust

## With the installed Mac kit

Use a kit that lists `staticlib` in `rattle-mac --help`. The 0.4.2 release predates this command. All you need is the installed compiler and the Xcode command line tools.

```sh
rattle-mac staticlib app.crates --unproved -o out
clang host.c -Iout out/librattle_exports.a $(cat out/link-flags) -o host
./host
```

For an example, put [app.crates](tests/app.crates), [dep.rt](tests/dep.rt), [app.rt](tests/app.rt) and [host.c](tests/host.c) in one directory. The client prints `add 42` and ends with `6 28 294 1 2`. Choose a fresh output directory for each build. Use `--name parser` to get `libparser.a`, `parser.h` and `parser.rs` instead.

Archive output requires `--unproved`. To check a library project's proofs separately, run `rattle-mac app.crates --prove --library`. That command produces no archive. No theorem covers the Mac library or its C client.

From this repository, `python3 -B macos/library/test_installed.py PREFIX` runs the example using `PREFIX/bin/rattle-mac` in a temporary directory.

For C, C++ and Swift, [generate a header and a Clang module map](bindings/README.md)
from the compiler's scalar signatures and check the exported names against
the archive. The generator runs from this checkout.

For Rust, [use the Cargo build dependency](rattle-mac-build/README.md).
The versioned crate asks the installed driver to build and link a library
from your project's sources. It also works from an offline package.

### Load a library from C++

Add [named.cpp](tests/named.cpp) to the same example directory. In a kit with
`--dylib` in `rattle-mac staticlib --help`, build the two crates and their C++ client.

```sh
rattle-mac staticlib app.crates --name arithmetic --unproved --dylib -o arithmetic
clang++ -std=c++17 named.cpp -Iarithmetic arithmetic/libarithmetic.dylib \
  -Wl,-rpath,@executable_path/arithmetic -o linked
./linked
```

The client prints `42`. The library's install name is `@rpath/libarithmetic.dylib`.
Move the executable and the `arithmetic` folder together. The loader looks beside
the executable even if your shell is in another directory.

With `--dylib`, choose a different `--name` for each library. Both its archive
and its dylib require an explicit call to `<name>_start()` before any other
function. An early call can terminate the host. A second start preserves state.
The generated header declares the C linkage. No proof covers this build.

For a separate app that loads a second library by path, run
`python3 -B macos/library/test_installed_dylib.py PREFIX` from the repository.
It checks both install names and both startup symbols, moves the apps and
libraries, and runs each client from two directories.

## With a checkout

```console
python3 macos/library/build.py --image MY_IMAGE parser.crates -o out
clang host.c -Iout out/librattle_exports.a $(cat out/link-flags) -o host
```

The crates of the manifest have no `main`, and one of them sets the `#[global_allocator]`. Each `#[unsafe(no_mangle)] pub extern "C" fn` in them is in `out/rattle_exports.h` and `out/librattle_exports.a`. The host calls them in its own process. A Rust host passes each line of `link-flags` as `-Clink-arg`. The compiler runs as for [`cross.py`](../cross.py): in an image, on Linux ARM64 (`--compiler`), or earlier (`--assembly`).

`out/rattle_exports.rs` has the same declarations for Rust, with a safe function for each export that takes no raw pointer and states no `requires`. The sources' `pub const` items with a literal value and their `#[repr(C)] pub struct`s are in both files. [`cargo/`](cargo) is an application that builds the library from its `build.rs`, again only when a source under `rattle/` changes.

With `--dylib` there is also a `librattle_exports.dylib`, which exports the same functions and nothing else.

The library starts when the host loads. Its runtime is the one of Rattle's hosted programs on Linux: a thread that calls in gets its own thread locals and borrows a stack.

With `--explicit-start` it starts when the host calls `void LIBRARY_start(void)`. Only the first such call does anything, on any thread. A call of another function before it ends the host with SIGILL and doesn't enter the library's functions.

A host can load several dynamic libraries beside one static one, each with its own state, heap and thread locals. A second copy of the same one has to be a file of its own.

## Calls from Python

```console
python3 macos/library/python/package.py --image MY_IMAGE --name shapes macos/library/python/shapes.crates -o shapes
python3 -c 'import array, shapes; shapes.doubled(array.array("d", [1.5]), report := shapes.Sample()); print(report)'
```

`package.py` makes a Python package whose functions run in Python's own process, on Python's own memory, through the standard library's `ctypes`. [`calls.py`](python/calls.py) checks every argument before the library is called:

| Rattle | Python |
| --- | --- |
| integers, `bool`, `f32`, `f64`, `char` | `int` in range, `bool`, `float`, a `str` of one character, and no other type |
| `#[repr(C)]` struct, by value or as a result | the package's class of the same name |
| `&T`, `Option<&T>` | a value of `T`, or `None` |
| `&mut T` | the package's record, or `ctypes.c_uint64(0)` and the like for a number |
| `&[T]`, `&mut [T]` | any buffer of `T` (`array`, `memoryview`, `bytearray`, NumPy), or a `ctypes` array of records |

A buffer has to be contiguous, aligned, of one dimension and of exactly this element, and writable for `&mut`. Memory that is lent as mutable may not overlap another argument. A `bool` or `char` in a lent record or buffer has to hold a value of its type. Python's lock is held while memory is lent, so no other Python thread changes it. An export that is `unsafe`, takes a raw pointer or states a `requires` is left out, and `package.py` says so. A Rattle panic still ends Python.

## A panic that the host survives

With `--contain` the host gets `bool try_NAME(..., result *)` in place of each function `NAME`, and `const char *LIBRARY_panic(void)`. A panic in such a call makes it false. The library is then retired: `LIBRARY_panic` has the message, which also went to standard error, every later call is false without entering the library, and as threads end their locals there aren't dropped. Other libraries in the process, and other copies of this one, go on. 

What this costs and doesn't do:

- Nothing is unwound or freed. The library's heap, its threads, the open files and the stack that the call borrowed stay until the process ends. So does each retired copy, and a host that loads a new copy after each panic grows. A thread's first call takes about 9 MiB of addresses and, for a small function, 0.1 MiB of memory.
- A call in progress on another thread runs on and then is false. It waits forever if it needs a lock that the panicking call held.
- Memory that was lent to the call as mutable may be half written. A result is not written.
- A panic on a thread that the library started ends the host, and so do `process::exit` and a bad memory access.
- The library takes the signals SIGILL and SIGTRAP as it loads, and passes on what isn't its own to the handlers that it found. A host that sets its own later has to do the same.
- A plain Rattle `panic!` has no message, unlike one in the Rust dialect. A full stack has none either.
- There are no Rust bindings and no Python package for such a library.

**No theorem covers a library**, nor the adapters and the runtime in it.

Any thread may call, also at the same time and on a small stack: the library's code runs on a borrowed stack of the default size of a Rattle thread. A thread's locals are dropped as it ends. What the library allocates comes from its own heap, so the host hands it back through an export. [`threads/`](threads) is a Rust host that does all of this, and `test_threads.py` runs it.

## Checking the proofs alone

```console
python3 macos/library/verify.py ~/rattle-kit parser.crates -o report
```

[`verify.py`](verify.py) has an installed kit check the contracts, theorems and typing of the crates, and writes `report/`: `result`, `goals.txt` with what the compiler said if a proof failed, `assumptions.txt`, the exports' C declarations and, if they passed, the MIR of each crate from the same copy of the sources. Before any proof it refuses a `main`, an unknown dependency, a type with no C declaration, and an export that is `unsafe`, takes a raw pointer or states a `requires`, since no C caller is held to that. `python3 macos/library/test_verify.py ~/rattle-kit` checks a [decision function](checked/policy.rt) against its [specification](checked/specs/Lib.antt), refuses a wrong one with its goal kept, and checks each refusal. It was run with kit 0.3.2.

It doesn't write the MIR of the whole library as one verified file, and it says nothing about the code that a compiler makes. The sources are read as text to find the exports, as for `build.py`, so an export that a macro writes is missed.

`python3 macos/library/test_abi.py --image MY_IMAGE` calls the functions of [the Linux ABI check](../../linux-arm64/c-abi/shapes.rt) as exports from C, with the preserved registers, and compares with the same C program written in C. A swapped pair of struct fields is noticed. The calls from Rattle to C with these shapes aren't run on a Mac: a library's exports call no foreign code, and a program's declared C functions take up to eight integers. It was run on macOS 27.3 with a current compiler at the baseline, Quick and `-O3`.

`python3 macos/library/test_decide.py ~/rattle-kit -o out` proves the decision function of `checked/`, writes the [bodies](from_bodies.py) of the sources that were proved, moves the sources away and compiles the bodies to a static and a dynamic library. A table of 16 inputs, with [answers worked out by hand](tests/table.c), runs from C through each. `test_decide.py --linux RATTLE out`, on ARM64 Linux, makes two more formats from the same sources: the archive of a relocatable object, and a shared library, with the proved MIR but for the compiler's name in it. The proof and the table are two results: the proof is about the Rattle source and its MIR, which has to be the same file for the bodies, and no theorem covers the libraries, whose 16 rows are a test. One changed operation gives another MIR and SHA-256. A function that admits a request that doesn't fit is refused by the proof, and its libraries for both systems miss rows.

`--check-with PREFIX` has an installed kit check the contracts, theorems and typing of the crates first, on the same copy of the sources that is compiled. A proof that fails fails the build and prints its goal. It says nothing about the code that the compiler then makes of them. `cargo/` does this when `RATTLE_CHECK` names the kit, and `test_proofs.py KIT --image=MY_IMAGE` checks a false contract's way through Cargo.

Limits:

- A host has room for one static library, since each has a runtime of the same names.
- The code counts on the distances between the library's three parts. The build makes each part as long as the distance to the next, and Apple's linker places them one after the other. If a linker does not, the library says so as it starts and ends the host.
- A Rattle panic ends the host, unless the library was built with `--contain`.
- The exports can't call foreign functions.
- A Mac caller packs scalar stack arguments by their size. A compiler from before 29 Dec 2026 reads them in multiples of 8 bytes, and with it an export that the two would read differently, such as one with a tenth `u16` behind a ninth `u8` or a `u128` behind one word, is refused by name.
- An export can't have the name of a function that the library's runtime calls, such as `write`. The build refuses it ([checks](../checks/COLLISIONS.md)).
- The declarations take scalars, pointers, references, C-layout structs and slices. They are read off the sources' text, so a type behind an alias or a macro is not found.
- `--compile-with "CMD"` runs any command that takes `MANIFEST -o FILE` as the compiler.
- A static constructor of the host's may run before the library starts, so it must not call it.

`python3 macos/library/test_dylib.py --image MY_IMAGE` checks the dylib of [`tests/`](tests): its ad-hoc signature, which one changed byte breaks, its install name and that it exports the four functions alone. A host that links against it and one that uses `dlopen` and `dlsym` get the same results, and each reports a function that the library has and doesn't export. The signature is the linker's own, with no developer identity, so it says nothing of who made the file. It was run with a Mac build of the compiler through `--compile-with`, since kit 0.3.2's compiler wants a `main`.

Test: `python3 macos/library/test_parts.py` links handwritten libraries and needs no Rattle compiler. `python3 macos/library/test_instances.py --image MY_IMAGE` uses one static and two dynamic copies of [`counter.rt`](instances/counter.rt) at once. `python3 macos/library/test_panics.py --image MY_IMAGE` panics in one of two copies of [`fragile.rt`](panics/fragile.rt) and goes on with the other. `python3 macos/library/test_python.py --image MY_IMAGE` calls [`shapes.rt`](python/shapes.rt) from Python in place, and checks that what doesn't fit is refused before the library is called. `python3 macos/library/test_library.py --image MY_IMAGE` calls a dependency's and an application's exports from C and from Rust in a sandbox that refuses a second process. `test_cargo.py --image=MY_IMAGE` builds the Cargo application offline, then edits its Rust and its Rattle. Measured on macOS 27.3.

`python3 macos/library/test_starts.py --image MY_IMAGE` starts one linked and two loaded copies of [`counter.rt`](instances/counter.rt) 300 times, and 100 times after the host has reserved 40 GiB of address space that nothing touches. Each start has its own totals, and the host's own mappings keep their contents and rights. A refused stack ends the process with SIGTRAP and no message. The run on record: macOS 27.3 on arm64, Apple clang 21.0.0, 300 of 300 and 100 of 100 starts.

`python3 macos/library/test_stacks.py --image MY_IMAGE` watches what [`stacks.rt`](stacks/stacks.rt) asks of macOS. The library never names a place: it takes the address that macOS gives. Before it is used, the runtime checks that the call didn't fail and that the mapping starts a page and ends below 2^47, without an addition that could wrap ([`placed.h`](../../rattle/compiler/backend/aarch64/macos/placed.h)). The test puts that check through its edges, refuses a bound that wraps, and gives the library a mapping that doesn't start a page and one that is too high, which it refuses. The stacks it got were aligned to the page, ended below 2^47 and had a 1 MiB guard, also when the test added a hint on ground that was taken. A thread stack that would wrap or can't be had is capped at 2^48 and refused by macOS, and the process ends.

Limits: these are observations of one Mac. The theorem's model is of Linux, where `mmap` gives an error or a page-aligned range that was free. That macOS does the same is assumed, and no theorem covers a library's start or the Mac runtime.
