# Reuse dependency proof records in a Mac job

After checkout, add these inputs to a pinned revision of [setup-rattle](action.yml)
that includes the cache option. Choose a trusted project with a main crate.
Sharing between jobs is off by default.

```yaml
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

The action keys a private job directory by project path, SDK version and build,
arm64 target, package version and checked baseline flags. The exact key adds
content hashes for tracked and nonignored files. This conservative key can
change after an unrelated edit. A prefix match restores an older store with
the same build settings. The installed driver's record checks decide which
dependencies can be skipped. They check the toolchain, commands, input files,
absent module alternatives, parent identities and output digests.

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
