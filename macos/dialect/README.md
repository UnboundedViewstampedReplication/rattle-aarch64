# Compare one Rust program on Apple Silicon

Use a development kit that lists `compare-rust` in `rattle-mac --help`.
The Homebrew 0.4.2 release predates this command. Install a native Rust
compiler with edition 2024 support and the Xcode Command Line Tools.

Keep the crate in its own folder. Try this in an empty terminal directory.

```sh
dir="$(mktemp -d)"
printf '%s\n' 'fn main() { println!("{}", 6 * 7); }' > "$dir/main.rs"
rattle-mac compare-rust --unproved "$dir/main.rs"
```

The example prints 42 once. The command builds separate copies with
`rustc` and the installed Rattle baseline compiler. It reports the Rust
version, edition and Rattle source revision on stderr. It includes the kit
version when the release metadata supplies one. Neither build checks proofs.

Both programs receive the same input and arguments. Put arguments after
`--` and pipe or redirect input. Each starts in an empty directory.
Only run trusted deterministic programs. Both run with your permissions.

| Status | Meaning |
| --- | --- |
| 0 | Same stdout and exit status, even for an agreed nonzero exit. |
| 1 | Different exit statuses or output. The report gives the first differing byte offset, counting from zero. |
| 2 | Invalid command or `rustc` refused the source. |
| 3 | Rust built the file but Rattle did not. Read the build diagnostic. For example, Rust unions are unsupported. |
| 4 | Setup, input, time or output failure. |

This compares one local `.rs` crate, including local modules. It does
not resolve Cargo dependencies or workspaces. Stderr is diagnostic only.
The comparison covers a single input. Standard input and combined output
per process are limited to 8 MiB each.

From this directory, check a kit with
`python3 -IB test_differential.py --installed "$KIT"`. The trial includes
a module, arguments, redirected input, a shared nonzero status, a deliberate
mismatch using process IDs and a refusal from each compiler.
