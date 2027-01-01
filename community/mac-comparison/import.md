# Try a project without editing it

From this directory, preview a plain project using Python 3.11 or newer.

```sh
python3 -B import_project.py fixtures/app.crates
```

Replace the example with the path to your own manifest. Each row shows the
crate name, relative root and dependencies. The Mac driver supplies an
implicit core dependency. The reader accepts trailing comments, quoted
paths, local Rattle roots ending in .rt or .rs, and dependencies in build
order. It follows the [public crates format](https://github.com/punnerud/rattle-mpe/blob/cca581aab7f892d1eed79e129a4be6d0dd98fdea/rattle/tools/rattle-mac/README.md#a-crates-file).
It uses no code or tools from the other port.

Only run a project you trust. This makes a temporary copy, not a sandbox.
Select our driver explicitly so a second installation cannot take its place.

```sh
driver="$(brew --prefix rattle-arm64)/bin/rattle-mac"
python3 -B import_project.py fixtures/app.crates --run "$driver"
```

The example prints 10. The JSON includes the build and program exit codes,
program output and hashes of the original project before and after the
trial. Compiler diagnostics go to standard error. The checked build covers
the program's MIR. It gives no theorem about the Mac executable.

The copy includes the manifest's directory and its descendants except
.git. Keep the project self contained, without links, devices or pipes.
Only the copied manifest is rewritten. The built program runs there and
the temporary files are removed when the command ends.

C and Rust rows appear in the preview, including features and compiler
flags. The installed checked driver cannot link them. Such rows and unknown
directives give the manifest line and stop the trial with status 2. No
dependency is fetched or dropped. For a separate, unproved route see the
[foreign manifest builder](../../macos/manifest/README.md).

Run the mapping and refusal checks with
`python3 -B test_import_project.py`. Append `"$driver"` to include the
checked example and require unchanged source hashes.
