# Direct Apple Silicon calls between Rattle, C and Rust

[The example](mix.rt) is a small library in Rattle's Rust dialect. Both
[the C program](host.c) and [the Cargo program](host/src/main.rs) call its
exports in the same process. Each passes its own function pointer to
`rat_mix`. That function calls `mixlib::twist` in a Rust crate, passes the
Rattle function `rat_adjust` as a callback to `c_apply` in C, invokes the
host callback and adds three to its return value.

[The parser](foreign.py) checks declarations and call sites and reuses the
[LLVM arithmetic lowering](../../llvm/lower.py). Clang emits optimized ARM64
assembly from the resulting IR, assembles it and links the objects into a
dylib. Rustc compiles the separate Rust provider, typed Rust adapters and
the Cargo host. No Rust version of the Rattle function is generated.

This is an experimental independent frontend for a bounded source subset.
It does not use or extend the generic Rattle bootstrap, change the existing
[worker bridge](../README.md), prove the code or implement a general Rattle
foreign ABI. Only run trusted sources with trusted tools. Foreign code and
its callbacks run with the host's permissions. A bad pointer, panic or crash
can terminate that host. Callbacks must be valid, non-null and must return
normally without unwinding.

## Run the tests

Use Apple Silicon, Python 3, Xcode command line tools and Rust 1.82 or newer
with Cargo. Run from the checkout root.

    python3 -B macos/ffi/llvm/test_llvm_ffi.py -v

The tests run both hosts against the example and a copy with only the
final Rattle addition changed. They compare seven inputs per build and host
with independent Python arithmetic. Each host checks one callback per
invocation. The tests also check signatures, rejected providers, symbols and
linkage. Only the parser checks run off Apple Silicon.

## Build and embed the library

The output path must be new. The following commands keep the Cargo build in
the temporary directory too.

    src=macos/ffi/llvm
    work=$(mktemp -d)
    lib="$work/products"
    python3 -B "$src/build.py" "$src/mix.rt" --c "$src/apply.c" \
      --rust "$src/mixlib.rs" -o "$lib"
    /usr/bin/clang -arch arm64 -std=c11 -I "$lib" "$src/host.c" -L "$lib" \
      -lrattle -Wl,-rpath,@loader_path -o "$lib/c-host"
    "$lib/c-host"
    cp -R "$src/host" "$work/host"
    RATTLE_LIBRARY="$lib" cargo run --offline --manifest-path "$work/host/Cargo.toml"

Each line contains the input, the direct result from `rat_adjust`, the value
received by the host callback and the final result. See `module.ll`,
`module.s` and `module.o` for the three representations of the Rattle code.
The output includes the original sources, C and Rust declarations,
`libprovider.rlib`, the adapter archive `libadapters.a` and
`librattle.dylib`. Only the Rattle exports appear in the dylib's public
symbol table. The builder checks the ARM64 slice, ad hoc signature and
exports before publishing the directory. `build.json` records file hashes
and the scope of the build.

## Accepted interface

Use [mix.rt](mix.rt) as the template. The first non-comment line is
`#![dialect(Rust)]`. A single optional `unsafe extern "C"` block declares
safe imports prefixed `c_`. Supply a single C file with exactly those
external definitions. Make other helpers static. The generated header is
force-included when compiling the C file. A single optional `extern "Rust"`
block follows with a `rust_path` crate name and a `rust_name` function name
per import. Use the prefix `rust_` for local names. Supply one standalone
Rust library file with public functions. The build refuses one that exports a
name which Rust's std takes from the system, such as `write`, since std would
then call that function. Generated Rust adapters type-check the function
signatures and use C calling conventions at the LLVM boundary. These imports
accept only `u32` values.

Define one or more `#[unsafe(no_mangle)] pub extern "C" fn` exports prefixed
`rat_`. Functions take one to four parameters and return `u32`. Parameters
are `u32` or, for C imports and exports, `extern "C" fn(u32) -> u32`.
A callback can be a parameter or an earlier unary export. Identifiers start
with a lowercase letter and use lowercase ASCII, digits and underscores.

Function bodies contain immutable `let` bindings followed by a result.
Each value is a call or a pure arithmetic expression. Call arguments are
expressions or callback names. Calls execute in source order. Arithmetic
accepts decimal `u32` literals, bitwise operations, literal shifts below 32,
parentheses, wrapping addition, subtraction and multiplication. No shadowing,
conditionals, recursion, generic types, structs, pointer arithmetic,
variadics, macros or contracts are supported. The parser accepts up to
32 KiB of ASCII with LF, line comments and at most 1024 tokens.
