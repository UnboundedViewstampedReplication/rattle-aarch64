# Reuse dependency proof records in a Mac job

After checkout, use this step with a trusted project that has a main crate.
Sharing between jobs is off by default.

```yaml
- uses: parasxos/rattle-arm64/setup-rattle@df48479d7a7fe0d281f0dc9894722e09f7ec686b
  with:
    version: '0.4.2'
    project: app.crates
    proof: checked
    cache: 'true'
```

Use a fresh Apple Silicon runner on macOS 26 or newer. Keep all project inputs
in the checkout without submodules. Enable sharing only for trusted writers
and readers. Records can contain project data and the compiler trusts whoever
created the original proofs. Keep secrets out of the store.

The action keys a private job directory by checkout and project path, SDK version and build,
arm64 target, package version and checked baseline flags. The exact key adds
content hashes for tracked and nonignored files. This conservative key can
change after an unrelated edit. A prefix match restores an older store with
the same build settings. The installed driver's record checks decide which
dependencies can be skipped. They check the toolchain, commands, input files,
absent module alternatives, parent identities and output digests.

Use a consistent absolute checkout path across jobs. The 0.4.2 driver
identifies project records by absolute source path. Moving the checkout
therefore starts a new store. The key hashes the path.

Changing a dependency invalidates its callers. An independent sibling can still
be reused. The program MIR check runs each time. It does not prove execution
on macOS. Only a successful job step with a new key and a nonempty store
requests an upload. The action never saves the built program.

Read the job summary for reused crate names and total bytes. These outputs
are available to subsequent steps.

| Output | Meaning |
| --- | --- |
| `cache-hit` | GitHub exact key restored (`true`), fallback (`false`), or empty on a miss or when disabled |
| `proof-hits` | Distinct reused dependencies during the build, excluding logic and records packed with the kit |
| `cache-bytes` | Total file bytes in the proof store before compression |

Run `python3.13 -IB setup-rattle/test_cache.py` from the repository root.
Set `RATTLE_HOST_PY` to the kit's `libexec/share/rattle/host` directory to
exercise the installed record code. The local test simulates three jobs with
fixture outputs and input lists. It does not contact GitHub or run a compiler.

## Three local jobs

On 1 January 2027 the Homebrew 0.4.2 kit on an M2 Max with macOS 27.3
checked the program MIR in each job. Each used a fresh Git repository at
the same absolute path and a separate temporary directory. We copied the
proof store locally between jobs. This exercises the compiler and action
scripts. GitHub cache transport has not been tested.

| Input | Output | Reused project records | Store bytes |
| --- | --- | --- | --- |
| First build | 25 | None | 17,623,374 |
| Fresh checkout | 25 | helper, caller, sibling | 17,623,374 |
| Edit helper | 26 | sibling | 17,623,374 |

The program adds two values. The caller gets five from the helper.
The sibling returns twenty. Changing five to six changed the exact key
and preserved the fallback prefix. The driver rejected both the old
helper input and the caller's dependency identity. Seven standard records
shipped with the kit are excluded from the reuse column.

Moving the repository to another absolute path caused a miss on the
first dependency before the path was part of the key. We stopped that
run and added the checkout path to the key. The first job's transport
key was recalculated against its original sources for the comparison.
