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

## What is reused after an edit?

Run `python3 -IB macos/bootstrap/check_invalidation.py KIT` with the kit
directory that contains `bin/rattle-mac`. It creates a private project.
Its app prints text from `include_str!` and a value from a dependency.
A second dependency passes that value through.

| Edit | Expected result | New baseline records |
| --- | --- | ---: |
| Initial build | first 4 | 3 |
| Point the crate directory at another local implementation | first 7 | 2 |
| Change the included text | other 7 | 1 |
| Change the dependency body | other 8 | 2 |

The example compares each edit with a fresh unproved build. It also checks
the two libraries using `--prove --library`. A separate edit breaks the
helper's proof import. Both fresh and warm project stores must refuse that
proof. The warm store rejects the stale helper record and reuses the
sibling. Both checks can use the kit's packed library records. The library
checks give no verdict about the executable.

## Sharing a baseline store

Two `rattle-mac project --unproved` processes can share a private local
`--store`. On a cache miss the driver takes one lock for the exact crate key.
Other keys can compile while the first build writes the shared dependency.
A waiter prints the crate, lock path, last recorded owner PID and elapsed
seconds. Press Ctrl+C to cancel that build. The PID is advisory.

Locks belong to open files. The OS releases them when their process exits.
Leave the files in `baseline/.locks` in place while builds are active. A
waiting build checks the entry again once it owns the lock. Only complete
entries with a matching checksum can be reused. A hard interruption can
leave temporary directories. The checked proof store is separate.

Run `python3 -IB macos/bootstrap/check_contention.py KIT` with a staged kit.
The test delays one object in a private compiler wrapper, cancels a
waiter and interrupts the writer. An independent program must run while
the lock is held and both projects must print 25 on retry.
