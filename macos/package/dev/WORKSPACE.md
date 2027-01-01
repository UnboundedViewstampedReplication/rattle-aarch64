# Test a local workspace on Apple Silicon

Use a kit where `rattle-mac test --help` lists `--workspace`. The 0.4.2
release predates this option. Use trusted projects only. Tests execute
without checking proofs and leave Maraca certificates alone.

To test every entry of a Rattle project, including its libraries, run

```sh
rattle-mac test app.crates --workspace --list
rattle-mac test app.crates --workspace --filter square
```

Omit `--workspace` to test just the last crate as before.

With Python 3.11 or newer, run the following in a Maraca workspace.
A directory with `maraca.toml` or the file itself also works as an argument.

```sh
rattle-mac test --list
rattle-mac test --timeout 10
```

The runner reads a local subset of [Maraca workspaces](https://github.com/apenugon/maraca/blob/31f54f6a2fa019b13abf0b2255c8a213d66bbcb9/src/workspace.rs).
A virtual root can list `[workspace]` with `members = ["packages/*"]`.
Exact member paths and explicit exclusions work too. A root package
participates alongside its members. Each tests its own crate from its
own directory. The graph includes local libraries named in
`[dependencies]` and the selected member's `[dev-dependencies]`.
For example, `mylib = { path = "../square" }` expects a member called
`mylib` there. Its `[seed]` can set `crate_name = "square"` and
`root = "src/custom.rt"`. Paths must remain inside the workspace.

Workspace roots keep their target declarations. Include `aarch64-linux`
if you specify targets. The runner uses the installed compiler without
selecting a version through Maraca. It refuses proof requirements, feature
configuration, external dependencies and version resolution. No download
or lockfile update takes place.

Filter by substring or exact compiler test ID. A successful selection exits
0. A test failure or timeout exits 1. Bad input, no matching tests or a
compilation failure exits 2. Ignored tests stay listed. An expected panic
must match its requested message when supplied.

From this checkout, `python3 -IB macos/package/dev/check_workspace.py KIT`
exercises a two-package project and the corresponding two-crate example.
Replace KIT with the directory containing `bin/rattle-mac`.
