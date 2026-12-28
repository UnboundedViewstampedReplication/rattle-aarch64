# One manifest for Rattle, C and Rust on Apple Silicon

[manifest_build.py](manifest_build.py) links Rattle crates with C sources,
standalone Rust files and offline Cargo packages into one signed Mac program.
The [example](example/project.toml) has one of each. It needs an installed kit,
the Xcode command line tools, Python 3.11 or later, Cargo and macOS 26. No
theorem covers the program. Use trusted code only, since Cargo runs build
scripts.

```sh
python3 -B macos/manifest/manifest_build.py "$KIT" macos/manifest/example/project.toml -o app
```

`--level o3` compiles each crate by itself at O3, and `o3-whole` all of them as
one object. They need a kit with the hosted compiler.

| Key | Meaning |
|---|---|
| `[[crate]]` | `name`, `root` and the `deps` above it. The last one has `main` |
| `c` | C files, compiled with Clang |
| `[rust]` | `name = "file.rs"`, a crate of one file that `#[rust_path = "name"]` reaches |
| `[cargo.name]` | A local package: `path`, and optionally `features` and `default-features` |

## Checks

```sh
python3 -B macos/manifest/check.py "$KIT" manifest
python3 -B macos/manifest/check.py "$KIT" shims
python3 -B macos/manifest/check.py "$KIT" callbacks
python3 -B macos/manifest/check.py "$KIT" collisions
```

* `manifest` builds the example, selects a Cargo feature and edits the package,
  and requires both in the output. A feature that the package lacks is refused.
* `shims` passes a slice and a text to Rust and borrows and drops a value that
  Rust owns, through what `rattle shims` writes. A declaration with another
  result type or slice type is refused by rustc.
* `callbacks` calls a Rattle export that only C refers to, at all three levels.
  Without its definition the link fails.
* `collisions` refuses an export named like a function that the Darwin runtime
  takes from libSystem, at baseline and O3, and calls an unrelated export. A C
  or Rust function with such a name is refused too, after the link.

## Limits

* The C interface passes numbers, `bool`, `char`, pointers, references, slices
  and function pointers. A struct by value and libSystem's variadic functions
  are refused. So is an export with more than eight parameters. The parameters
  are read from the text of the `extern "C"` blocks, so a declaration that a
  macro writes, or a type alias, is refused.
* Narrow arguments are extended as Darwin expects. The example tests that for
  Rust, not for C.
* C may call an export on a thread that runs Rattle code. A thread that C or
  Rust started is not supported.
* The collision check covers the runtime's own imports. An export that has the
  name of another libSystem function replaces it, as on Linux.
