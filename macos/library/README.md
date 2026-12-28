# A static library for C and Rust

```console
python3 macos/library/build.py --image MY_IMAGE parser.crates -o out
clang host.c -Iout out/librattle_exports.a $(cat out/link-flags) -o host
```

The crates of the manifest have no `main`, and one of them sets the `#[global_allocator]`. Each `#[unsafe(no_mangle)] pub extern "C" fn` in them is in `out/rattle_exports.h` and `out/librattle_exports.a`. The host calls them in its own process. A Rust host passes each line of `link-flags` as `-Clink-arg`. The compiler runs as for [`cross.py`](../cross.py): in an image, on Linux ARM64 (`--compiler`), or earlier (`--assembly`).

The library starts when the host loads. Its runtime is the one of Rattle's hosted programs on Linux: a thread that calls in gets its own thread locals and borrows a stack.

**No theorem covers a library**, nor the adapters and the runtime in it.

Limits:

- A host has room for one such library: its parts are at fixed distances, which `link-flags` states.
- A Rattle panic ends the host.
- The exports can't call foreign functions.
- The header takes scalars, pointers and slices of scalars.
- A static constructor of the host's may run before the library starts, so it must not call it.

Test: `python3 macos/library/test_library.py --image MY_IMAGE` calls a dependency's and an application's exports from C and from Rust in a sandbox that refuses a second process. Measured on macOS 27.3.
