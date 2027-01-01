# Build from another directory

Use a kit that lists `rattle-mac project` in its help. Release 0.4.2
predates this command. As with other builds, use trusted projects only.

From a checkout, try the [two crate example](../package/dev/test-example).
The project file is relative to the shell. Every other relative path
starts beside that file. An absolute path works for either.

```sh
out="$(mktemp -d)"
rattle-mac project macos/package/dev/test-example/app.crates \
  --jobs 2 --work "$out/work" --store "$out/store" -o "$out/app"
"$out/app"
```

The program prints 25. One file can be a `.rt` or a Rust dialect `.rs`.
Use the extension alone for `.rs`. Keep `#![dialect(Rust)]` inside a
`.rt` file when you need Rattle contracts.

| Mode | Inputs | Options |
| --- | --- | --- |
| Checked by default | A single file or Rattle `.crates` | `--jobs` limits concurrent proof checks by crate. `--store` selects a proof cache below `proofs/`. Add `--prove` to allow proving missing library records. |
| Bootstrap with `--unproved` | The same inputs | `--jobs` limits concurrent crate builds. `--store` selects the `baseline/` object cache. `--library DIR` replaces the kit's `lib` directory. Supply compatible precompiled files for all seven libraries. |
| Mixed with `--unproved` | A [TOML manifest](../manifest/README.md) or `--manifest` with a mixed `.crates` | C and Rust builds require the corresponding developer tools. This mode refuses `--jobs`, `--store` and `--library`. |

Use `--work DIR` with any mode for a temporary build directory under DIR.
Place work and store outside the project and kit. Select a new output file.
Use a private cache. The checked verdict covers the program's MIR. Neither
mode proves the Mac process.

Run `python3 -IB macos/bootstrap/check_project.py KIT` with the kit directory
that contains `bin/rattle-mac`. It tries each row above and checks that
unsupported combinations leave no output.
