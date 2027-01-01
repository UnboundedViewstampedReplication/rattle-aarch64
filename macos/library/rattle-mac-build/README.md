# Link a Rattle library from Cargo

Use an Apple Silicon Mac on macOS 26 or newer with Rust 1.82 or newer,
the Xcode Command Line Tools and a kit that lists `staticlib` in
`rattle-mac --help`. The 0.4.2 Homebrew release predates that command.
This library makes unproved archives. No theorem covers the linked program.

## From a Rust application

Add the following to the application's `Cargo.toml`. Check the resulting
`Cargo.lock` into your project to keep the exact Git revision. The compiler
comes from the installed kit. Cargo fetches the build dependency for you.

```toml
[build-dependencies]
rattle-mac-build = { version = "=0.1.0", git = "https://github.com/parasxos/rattle-arm64", branch = "main" }
```

Put a trusted library and its `app.crates` in a dedicated `rattle/`
subdirectory. Keep all its sources there. Cargo watches that directory
and the driver on PATH. Use one library per application.

In `build.rs` use

```rust
fn main() {
    rattle_mac_build::compile_unproved("rattle/app.crates");
}
```

Include the generated declarations at the top of `src/main.rs`.

```rust
include!(concat!(env!("OUT_DIR"), "/rattle/host_rattle.rs"));
```

For a working example, copy [the shop project](../cargo/rattle) and
[its complete main.rs](../cargo/src/main.rs) into your new application.
Use the build script above. Run `cargo run`. The client calls Rattle with a
slice of records and doubles three numbers in place.

```text
Rust says 42 over 2 lines, limit 100, [2, 4, 6]
```

## Transfer the build dependency offline

On a machine with this source directory, run `cargo package --offline`.
Copy `target/package/rattle-mac-build-0.1.0.crate` to the new application's
root and unpack it with `tar -xf rattle-mac-build-0.1.0.crate`. For that
route use this dependency entry in place of the Git one.

```toml
[build-dependencies]
rattle-mac-build = { version = "=0.1.0", path = "rattle-mac-build-0.1.0" }
```

Run `cargo run --offline` with the kit installed. No compiler checkout,
image, registry access or Rattle environment variables are needed. The
build dependency is distributed as source and has no Rust dependencies.

From a checkout, `python3 -IB macos/library/test_build_dependency.py KIT`
packages the crate, extracts it into a new Rust application in a path
with spaces and checks the output using `KIT/bin/rattle-mac`.

## Make a broken promise fail Cargo

For a project with source contracts, change the call in `build.rs` to

```rust
fn main() {
    rattle_mac_build::check_then_compile("rattle/app.crates");
}
```

This needs a kit whose `rattle-mac staticlib --help` lists
`--check-contracts`. Keep the library in its own directory, outside
Cargo's build outputs. The driver snapshots that directory without
following links. Both the library proof check and the unproved archive
build use that copy. The build script clears its previous archive and
generated Rust declarations before checking the new sources. A failed
check stops Cargo before it links the application.

Use explicit `#[unsafe(no_mangle)] pub extern "C"` exports with
`bool`, `f32`, `f64` or signed or unsigned 8, 16, 32 or 64 bit integers.
A function can also omit its return type. The checked path refuses
pointers, slices, records, unsafe exports and exports with `requires`.
The binding generator reads declarations from source. Avoid macro
generated interfaces and type aliases.

The proof applies to the Rattle library's source contracts. Calls to
declared foreign functions rely on their declared behavior. Rust must
pass valid values with the agreed layout. The wrappers, ABI, runtime,
archive and Rust application have no theorem here. `compile_unproved`
continues to skip the source proof entirely.

From a checkout, run `python3 -IB macos/library/test_checked_cargo.py KIT`
with Rust 2024 support. The test changes a promise from 42 to 43 while
keeping the function and caller unchanged. It checks Cargo's failure and
absence of both generated files, restores 42 and runs `cargo test` again.
