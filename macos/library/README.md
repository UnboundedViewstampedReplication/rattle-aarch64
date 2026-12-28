# A static library for C and Rust

```console
python3 macos/library/build.py --image MY_IMAGE parser.crates -o out
clang host.c -Iout out/librattle_exports.a $(cat out/link-flags) -o host
```

The crates of the manifest have no `main`, and one of them sets the `#[global_allocator]`. Each `#[unsafe(no_mangle)] pub extern "C" fn` in them is in `out/rattle_exports.h` and `out/librattle_exports.a`. The host calls them in its own process. A Rust host passes each line of `link-flags` as `-Clink-arg`. The compiler runs as for [`cross.py`](../cross.py): in an image, on Linux ARM64 (`--compiler`), or earlier (`--assembly`).

`out/rattle_exports.rs` has the same declarations for Rust, with a safe function for each export that takes no raw pointer and states no `requires`. The sources' `pub const` items with a literal value and their `#[repr(C)] pub struct`s are in both files. [`cargo/`](cargo) is an application that builds the library from its `build.rs`, again only when a source under `rattle/` changes.

The library starts when the host loads. Its runtime is the one of Rattle's hosted programs on Linux: a thread that calls in gets its own thread locals and borrows a stack.

**No theorem covers a library**, nor the adapters and the runtime in it.

Any thread may call, also at the same time and on a small stack: the library's code runs on a borrowed stack of the default size of a Rattle thread. A thread's locals are dropped as it ends. What the library allocates comes from its own heap, so the host hands it back through an export. [`threads/`](threads) is a Rust host that does all of this, and `test_threads.py` runs it.

Limits:

- A host has room for one such library: its parts are at fixed distances, which `link-flags` states.
- A Rattle panic ends the host.
- The exports can't call foreign functions.
- The declarations take scalars, pointers, references, C-layout structs and slices. They are read off the sources' text, so a type behind an alias or a macro is not found.
- `--compile-with "CMD"` runs any command that takes `MANIFEST -o FILE` as the compiler.
- A static constructor of the host's may run before the library starts, so it must not call it.

Test: `python3 macos/library/test_library.py --image MY_IMAGE` calls a dependency's and an application's exports from C and from Rust in a sandbox that refuses a second process. `test_cargo.py --image=MY_IMAGE` builds the Cargo application offline, then edits its Rust and its Rattle. Measured on macOS 27.3.
