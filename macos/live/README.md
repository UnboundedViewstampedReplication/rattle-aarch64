# Stateful local development

Run trusted deterministic programs on an Apple Silicon Mac. Each action starts a
new executable. The host keeps the JSON value returned by the last successful
action. It does not preserve process memory, threads, files or sockets.
There is no sandbox. Builds and runs have no proof of correctness.

From the checkout root, create a score keeper. Point `PREFIX` at a local
[bootstrap installation](../bootstrap/README.md).

```sh
tool="$PWD/macos/live.py"
python3 "$tool" new game
cd game
python3 "$tool" watch --native "$PREFIX" main.rt
```

With a local Linux ARM64 Docker image containing this checkout's compiler,
replace `--native "$PREFIX"` with `--image MY_IMAGE`. For a compiler on a
different machine, use [cross.py](../README.md) to prepare assembly and run
`python3 "$tool" build program.s`. A native build can take `--cache DIR` outside
the project. `load ./program` accepts a trusted executable directly.

Open a second terminal in the checkout root.

```sh
tool="$PWD/macos/live.py"
cd game
python3 "$tool" send win
python3 "$tool" status --show-state
```

The score should be 10. Change `AWARD` in `main.rt` to 20 and save. Wait for
`activated`, then send `win` again. The score should be 30. Run
`python3 "$tool" undo` to restore the previous program while keeping 30.
Another win now adds 10. Stop watching with Ctrl-C.

## What runs

* The first argument is `migrate` or the action name. Further words from
  `send` follow as separate arguments. The program reads one line of JSON
  from standard input and writes one JSON value to standard output.
* A first migration receives `null`. Later migrations receive the last state,
  including when undo runs the older code. Handle each supported shape or
  return a nonzero status to decline it.
* Invalid JSON, timeouts, a failed build or a refused migration leave the
  previous version and state intact. The default action limit is 5 seconds.
  The state limit is 1 MiB of normalized JSON. The build limit is 600 seconds.
* `watch` builds after two matching scans of the root and local `.rt`, `.rs`
  and `.crates` files. An assembly project watches its input file. The tool
  checks the digest again after compilation. A failed edit waits for another
  change. Restart the watcher after changing the compiler or external library.
* `.rattle-live.sqlite` stores executables, states, proposals and event history.
  Eight active revisions per session are retained. The database is local,
  private and unencrypted. Use only a trusted database. SQLite commits code
  and state together. A lost response after commit can leave an action applied.
  Check the state before repeating an action. External effects cannot be undone.

## Compare an edit before deciding

Use a distinct editor name for each stream of proposed changes. Separate
worktrees can share one database with `--db /absolute/path/to/state.sqlite`.
Keep the source directories separate. The tool does not merge files.

```sh
python3 "$tool" --editor alice load ./new-program
python3 "$tool" pending
python3 "$tool" trial TICKET win
python3 "$tool" approve TICKET
```

Replace `TICKET` with the exact proposal ID. Alternatively use `reject TICKET`.
The newest successful proposal replaces that editor's previous proposal in
this session. With `--editor NAME`, `build`, `watch` and `load` only stage.
Without an editor name, these commands directly activate trusted local builds.

Staging runs the candidate's migration before approval. A trial runs both
executables concurrently with the same arguments and the same JSON input.
It compares normalized output and commits neither result. For a changed
schema, `trial --migrated TICKET win` passes the migrated input to the
candidate. The result reports whether the two inputs were identical. A
failed trial reports an error. Approval checks that the current version and
state still match the proposal. If they changed, stage again.

## Sessions and events

```sh
python3 "$tool" fork alternate
python3 "$tool" --session alternate load ./new-program
python3 "$tool" --session alternate send win
python3 "$tool" --session alternate undo
python3 "$tool" --session alternate trace
python3 "$tool" status
```

Fork copies the current executable and state. Each session has its own
activation history, proposals and rollback. Actions commit in sequence.
`trace --after N` returns up to 100 committed events after sequence N, with
timestamps and version information. CLI build failures appear in the event
stream. Traces omit state, arguments and program output. The local owner's
`status --show-state` requests private data explicitly.

The Python function `editor_request` in [live.py](../live.py) supports
`status`, `trace`, `pending`, `trial` and staging a trusted executable.
Approval and rejection remain with the local owner. This API limits commands.
It cannot restrict a caller that can run arbitrary code or edit the database.

## Check the implementation

Run `python3 -B macos/test_live.py -v` from the checkout root. Tests compile
C fixtures, exercise crash recovery and on Apple Silicon link a handwritten
assembly probe through the Darwin gate. An optional Rust test checks the score
logic with a Rust entry point. To compile and run the actual Rattle scaffold,
set `RATTLE_LIVE_NATIVE` to a bootstrap prefix or `RATTLE_LIVE_IMAGE` to a
local Linux ARM64 image before testing.
