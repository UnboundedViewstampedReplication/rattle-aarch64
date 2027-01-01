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
