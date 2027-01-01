# One manifest for Rattle, C and Rust on Apple Silicon

[manifest_build.py](manifest_build.py) links Rattle crates with C sources,
standalone Rust files and offline Cargo packages into one signed Mac program.
The [example](example/project.toml) has one of each. It needs an installed kit,
the Xcode command line tools, Python 3.11 or later, Cargo and macOS 26. No
theorem covers the program. Use trusted code only, since Cargo runs build
scripts.

## Installed preview

A kit built from this tree accepts a mixed [app.crates](example/app.crates)
or the existing [project.toml](example/project.toml). Copy the example
directory anywhere. In that directory use Rust with Cargo, the Xcode
command line tools and the following command.

```sh
rattle-mac manifest app.crates --unproved -o app
./app
```

The released 0.4.2 launcher predates this command. Mixed programs require
`--unproved`. The usual checked route for Rattle alone stays separate.

Paths in a crates file are relative to its directory. Quote spaces. Give
dependencies before the crate that uses them. The last Rattle row supplies
the entry point.

| Row | Meaning |
| --- | --- |
| `helper c:helper.c cflag=-DSCALE=4` | One or more C sources followed by individual Clang flags. Clang runs in each source directory. |
| `greeting rust:greeting/Cargo.toml` | Local package with default features. Use TOML for feature selection. |
| `local rust:local.rs edition=2021 greeting` | Standalone Rust file. Name earlier Rust dependencies after the edition. Omitted editions default to 2024. |
| `app app.rt std helper local greeting` | Rattle root with named dependencies. Only Rattle crates supply interfaces. Foreign symbols are resolved at link time. |

From the checkout, `python3 -IB macos/manifest/test_installed.py "$KIT"`
exercises a separate project, a C macro, Rust 2021, a Cargo dependency and
a second Rattle crate. It also checks that missing consent for unchecked
code and an unknown Rust edition both leave no output.

## From a checkout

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
