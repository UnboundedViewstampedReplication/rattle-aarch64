# Restricted comparisons and background verdicts

These are separate opt-in commands. They do not change the default behavior
of [live.py](../live/README.md), stage code, approve proposals or enable MCP
commands.

## Compare with a restricted input

On Apple Silicon, Python 3.9 or later and the system
`/usr/bin/sandbox-exec` are required. The operating system or an outer
sandbox can refuse to apply the policy. Start with the probe.

```sh
python3 -B macos/trials/trial.py --probe
```

A successful probe means that the host launched `/usr/bin/true` under the
profile. If the launcher is missing or refuses the policy, the command
reports `unavailable` and exits 2. There is no fallback. The probe does not
test every policy rule or establish that a particular app will work.

Given an existing trusted live database, compare the active executable with
another thin arm64 executable. For a score keeper with a scalar state use

```sh
python3 -B macos/trials/trial.py --db game/.rattle-live.sqlite \
  --share-scalar ./candidate win
```

The default projection is `{}` for an object and `null` otherwise.
`--share points --share level` copies those two top-level scalar fields from
an object. Missing keys and nested values are refused. `--share-scalar`
explicitly includes the whole scalar value. Only share public data. Arguments
are also visible to the children and may be visible to other local processes.

The launcher reads a SQLite snapshot in read-only mode. It starts the two
programs through [restrict.sb](restrict.sb) with an empty environment, a
private working directory per child and a pipe containing identical input.
It checks the two JSON results in memory and emits only the version and
match flag on success. Failed runs return a generic refusal and exit 1.
A completed comparison exits 0 even when the flag is false. No migration
or activation occurs. A program that needs an omitted field may refuse.

The profile defaults to denial. It permits the selected image, system
libraries and named startup queries for memory, CPU and OS version. The
dynamic loader can open the root directory and inspect metadata for the
system library mount points. This grants no access to the contents of
private directories. Network access stays denied. There is a per-process
timeout and a 1 MiB output limit. This
is a local developer check. It has no memory quota, side-channel protection,
or guarantee against malicious code. Use trusted candidates. Do not first
stage a candidate with the ordinary live editor workflow if a restricted
trial is required, since ordinary staging runs a migration with full state.

## Queue and monitor a verdict build

The native Mac bootstrap has no proof driver. This command uses the Linux
compiler and the external-module interface in
[tests/outside](../../rattle/tests/outside/BUILD.bazel). The source is a
self-contained `.rt` file, or a program directory containing `src/main.rt`
and optional `proofs/`, `specs/` and `lemmas/`. Only the standard library
dependency is configured. The generated crate name is `program`.

```sh
python3 -B macos/trials/proof.py start macos/live/main.rt --store "$STORE"
python3 -B macos/trials/proof.py status macos/live/main.rt --store "$STORE"
```

Use a private, trusted store outside your source tree. The first call
snapshots the inputs and starts a detached worker. The second reports the
status for the exact current input. Edits change the job ID. Run `start`
again for the new version. A job that finishes later cannot claim the new
input. Each job has a lock. Interrupted workers release their lock, and
`status` then reports pending. Retry with `start`.

On a Mac the worker leaves the job pending. On a prepared Linux host with
the same job directory available, use the job ID printed by `start`.

```sh
python3 -B macos/trials/proof.py worker "$JOB" --store "$STORE" \
  --tree /absolute/path/to/rattle --bazel /absolute/path/to/bazel
```

Use a full trusted Linux [compiler checkout](../../rattle/README.md)
including `build/rattle`, its cached dependencies and the local Bazel binary
matching `.bazelversion`. The two options also work with `start` and
`status` on Linux. Supply both to `status` to validate a stored result
against those tools. Without them, status displays a historical result
marked `toolchain_checked: false`. A Mac can read a shared Linux result
this way without claiming a local toolchain check.
No network transfer is performed by the queue. Use a store with reliable
file locks and atomic rename, or transfer an idle job directory between
machines through a trusted channel. The snapshot and logs contain source
and compiler diagnostics.

The worker makes a fresh workspace from the snapshot. It analyzes the
`//:program` target with Bazel `aquery`, requires a `RattleVerdict` action
for that target, refuses trial, partial, explicitly unproved and additional
axiom flags on that action, and runs a normal build with validations enabled.
Bazel dependency fetching is disabled. Bazel or compiler caches can supply
previously checked results. `verdict-build-completed` reports a successful
build of this configured target. It does not assert a fresh proof replay,
establish the provenance of a live candidate, or prove a Mac executable.

The job ID covers the application files, generated rule template and build
flags. The worker checks the selected compiler, Bazel executable, checkout
and Bazel paths, MODULE.bazel, files in the bazel directory and the worker
script. A completed record is reused only when these fingerprints match
and the stored action graph still has the recorded digest and a qualifying
verdict action. Reuse returns `cache_reused: true`. Changed or damaged
inputs require a new build. The rest of the checkout, transitive toolchain
and external caches remain trusted. Use a new store after changing those.
Missing tools or unavailable analysis return a pending result. A worker
without its tools preserves existing historical evidence. A failed build,
refused action or timeout cannot produce a successful verdict record.

## Tests

```sh
python3 -B macos/trials/test_trials.py -v
python3 -B macos/trials/test_trials.py --require-sandbox -v
```

The second command fails if the sandbox or Xcode tools are unavailable,
or if a test filter prevents the actual denial check from running. The native check
compiles a local C fixture, attempts to read only a temporary test file and
checks the data projection. It performs no network request. On Linux set
`RATTLE_PROOF_TREE` and `RATTLE_BAZEL` to exercise the real verdict build.
Missing prerequisites are reported separately from the portable checks.
