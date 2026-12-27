# Native developer checks

Use a trusted prefix produced by the [Mac bootstrap](../bootstrap/README.md).
On Apple Silicon, install Apple's command line tools and a rustc supporting
edition 2024. From the repository root run

```sh
python3 -B macos/checks/developer.py "$PREFIX"
```

All build products are temporary. A failed operation stops the check. Each
reported result applies to this example, prefix, machine and toolchain only.

* P04 builds a two-crate variant of the score keeper. It compares the complete
  signed executable bytes from clean builds, cached builds and actual watcher
  activations in SQLite, before and after a source edit. A win must score 10
  before the edit and 11 afterward.
* P05 records each completed bootstrap subprocess in the build driver. Repeating
  an unchanged build must execute only the link. Editing the application must
  reuse the unchanged rates crate and recompile the application.
* P07 ends a separate driver process immediately after the application's codegen
  interface succeeds. Recovery must reuse the completed rates crate, rebuild
  the application and match the clean result. A barrier then forces two fresh
  writers to compile the same rates object before either can publish it. Both
  builds must match the clean program and leave a reusable cache.
* P09 passes the same [score.rs](score.rs) file to the native bootstrap and
  rustc. Both programs must match an independent expected result on three inputs
  including a wrapping arithmetic case. The bootstrap accepts a Rust dialect
  root directly even though the project wrapper expects `.rt` roots.
* P13 links the exact same object files to ELF and to a Mac image and compares
  the unique baseline symbol `score::weighted_score` using [validate.py](../validate.py).
  Helpers and specialized instances cannot substitute for this non-generic
  function. Changing one byte in a private, unexecuted copy must trigger a
  mismatch. This checks the selected machine code bytes only.

## Cache boundaries

Keep each crate in its own directory. Keep SQLite state, executable outputs,
logs and the cache outside every crate root. A crate can read neighboring data
with `include_str!`, so the cache hashes every file under its root. Putting a
database there can invalidate a cache hit on every action, or stop publication
if that file changes during a build. An adjacent executable can invalidate its
crate and every dependent crate. Watching uses a different rule and monitors
`.rt`, `.rs` and `.crates` files. Restart after editing other inputs.

## Preflight without a compiler

`python3 -B macos/checks/test_developer.py -v` checks cache boundaries and,
on Apple Silicon, runs a synthetic compiler interface and a handwritten
assembly fixture through Apple's linker, the cache and the real watcher.
A separate test compiles the reference with rustc if present. No preflight
test awards an acceptance ID or runs a Rattle compiler.
