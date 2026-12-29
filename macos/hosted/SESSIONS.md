# Compare edit sessions with clean builds

[sessions.py](sessions.py) edits a small project while a compiler watches it. It
compares each build with a clean one, and checks that a failed build leaves the
app that runs alone and nothing that could pass for its own product. It runs on
Apple Silicon and on ARM64 Linux. All builds are **unproved**.

Run from the repository root with Python 3.11 or later, a trusted full `rattle`
for the machine, the matching library sources, and a new report. On a Mac it also
needs the Xcode command line tools and rustc.

```sh
python3 -B macos/hosted/test_sessions.py
python3 -B macos/hosted/sessions.py "$RATTLE" --library "$LIBRARY" -o report.json
```

`--prefix` gives `live.py` an installed kit. Without it, the check makes a
[bootstrap prefix](../bootstrap/README.md) with the given compiler.

## The edits

[Three crates](sessions-example/) build on each other. Every edit is in
[the lowest one](sessions-example/shapes.rs), so what changes above it does so
only because of its dependency. Each edit comes on top of the one before.

| State | Edit |
|---|---|
| `original` | none, the first build |
| `body` | the body of a private function |
| `generic` | the body of a generic function, which callers have copies of |
| `literal` | a constant that callers use |
| `text` | a string that gets longer |
| `layout` | the order of a struct's fields, and a wider one |
| `revert` | the original file again |
| `invalid` | a type error |
| `repair` | a third value for the constant |

## The sessions

* `rattle build --incremental` builds again when asked, and `--watch` by itself.
  Both patch their last program. Each is run with Quick and with `--baseline`.
* `live.py watch` keeps finished crates in a [cache](../bootstrap/README.md) and
  the last good program in its store. It uses the baseline generator.

## What each build has to do

A **successful build** has to be like a clean one, which a new process makes of
all ten crates into an empty folder.

* The compiler's own sessions have to give the same messages and a program with
  the same output for 15 inputs. Rustc's answers are in
  [expected.json](sessions-example/expected.json), and both have to equal them.
  The patched file has other bytes, which the
  [reference](../../rattle/docs/REFERENCE.md) allows. So the check also compares
  each function's instructions, with every address replaced by the function that
  it leads to or by a mark.
* The program that `live.py` activates has to have the clean build's bytes.

A **failed build** has to be told apart from the last app that runs.

* The session has to say `failed`, with a clean build's message, and leave no
  file at its output path. The clean build has to fail too and leave none.
* An app that was started from the last good build has to keep running and give
  that build's answers, during the failure and after the repair. On Linux it runs
  the very file that the session wrote, so its open file has to keep that build's
  digest as well.
* `live.py` has to report `rejected`, keep the version and answer the next action
  with the last good program.
* An incremental session that ends on a failed build has to exit with 1 and leave
  an empty folder.

A Mac runs the session's program after [macos.rt](../../rattle/compiler/cli/src/macos.rt)
has made a signed Mac program of it, in which the project's functions have to keep
every instruction.

## Recorded runs

| | [Mac](sessions-results-mac.json) | [Linux](sessions-results-linux.json) |
|---|---|---|
| System | Apple M2 Max with macOS 27.3 | ARM64 container with Linux 7.0.14 on the same Mac |
| Compiler | `rattle/` of commit 5ced2b3c5 | commit 770aa00d2713 |
| `live.py` | a bootstrap prefix with this checkout's `rattle-native` | a prefix made by the check |
| Time | 35 minutes on a very busy machine | 3 minutes |

Both runs passed every state in all four of the compiler's sessions and in
`live.py watch`, with this checkout's library.

* **Answers:** all 32 successful builds of the compiler's sessions, and the clean
  ones, gave rustc's.
* **Code:** each patched program had the same code in all of its 27,157 functions
  as the first program of a new session at the same sources. Against the clean
  build, only `_start` differed with `--baseline`. With Quick, 56 of the 380
  functions did, before any edit and after each one. Quick optimizes a clean build
  across crates, while a session keeps each crate replaceable.
* **Files:** each edit patched the same file, except that on Linux the repair wrote
  a new one, because the old one was still running.
* **Failure:** the message was the clean build's, and `app` was gone. While the
  session goes on, the last good program stays beside it as `app.partial`.
* `live.py` activated eight programs, each with the clean build's bytes, and kept
  version 7 through the failure.

## Limits

* A session has no Mac output of its own: the compiler refuses `--incremental` and
  `--watch` with `--target aarch64-macos`.
* The Mac writer refuses a patched program once a function has outgrown its place,
  with `invalid executable function`. The session moves such a function into spare
  room, so the file no longer lists its functions in order. The check then sorts
  that list, which changes no loaded byte, and the report names each program that
  needed it: from the layout edit on, all of them.
* Every new program is a new process. No check here changes one that runs. The
  [latency measurement](../latency/README.md) shows how much time a session saves.
* The code comparison only marks addresses of data. Wrong data shows in a program's
  answers, or not at all.
* One small project, one kind of error, 15 inputs. Damaged files, two quick edits
  and prebuilt crates are in the compiler's own
  [session tests](../../rattle/tests/unproved/sessions.sh), and interrupted builds
  in the [developer checks](../checks/README.md).
