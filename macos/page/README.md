# A live page for a running program

`serve.py` runs a Rattle program behind a page on 127.0.0.1. A click runs one
action in a fresh process, as [macos/live.py](../live.py) does. Saving the
source builds it, migrates the state and swaps it in. The page follows.

```sh
export RATTLE_PREFIX=/path/to/rattle   # an installation or bootstrap prefix
cp macos/page/app/main.rt /some/new/directory/
python3 macos/page/serve.py --native "$RATTLE_PREFIX" /some/new/directory/main.rt
```

Open the printed URL. It carries the owner token of this run. Every request has
to name the exact Host, every POST the page's own Origin, and every API call
the token.

`python3 -B macos/page/test_page.py` (with `RATTLE_PREFIX` set) builds the
sample, clicks and reloads in headless Chrome with a fresh profile, edits the
source, and checks that another origin, host or token is refused.

## Where an element came from

[demo/](demo) is a program in three crates. `page` builds the elements, `widgets`
is a component library and `main.rt` uses both. `text!` and `button!` record
file, line and column, `within!` the chain of calls, and `unmarked` nothing,
which the page reports as such. The "source" button shows those lines from the
source that the running version was built from. `release.crates` takes
`page/release.rt` instead: the same program with no marks in its output or binary.

`python3 -B macos/page/test_marks.py` checks locations and chains of elements
from two crates, the release build, and the page.

Marks are made by these macros only. Code that builds elements another way has none.

## A timed drawing

`serve.py --tick 0.1 demo/scene.crates` also sends the action `tick` ten times a
second and draws the shapes that `circle!` and `rect!` make. A save swaps in
between two ticks and the state goes on. Every step is journaled with its state
before and after, and `App.replay` runs the journal again with the programs that
ran then. A click on a shape shows where it was drawn; Pause stops the timer.

`python3 -B macos/page/test_scene.py` edits the tick while it runs, checks the
count of ticks, replays, and selects the ball. Replaying old steps with the new
program has to fail.

Each tick is a process, so the rate is modest and not guaranteed. Replay is
exact only for a program that reads nothing but its input. The journal keeps
the last 10,000 steps, state included, unencrypted.

## Editors with their own copies

"Add editor" on the owner's page makes a copy of the source outside the project
(in `PROJECT.editors/NAME`) and shows a token for it. With that token a tool can
call two things: `POST /api/editor/build`, which builds the copy and stages it,
and `GET /api/editor/status`. Everything else is refused to it. On the page the
owner swaps a proposal in or rejects it, undoes a swap, and writes an editor's
changes back with "Keep in my files", a three-way merge against what the editor
was given that writes nothing if a save of the owner's overlaps. What it writes
is planned in the database first, so a server that dies there finishes at its
next start, and a save in the last moment is merged too (`test_keep.py`).

A restart keeps what the owner chose: the version that was swapped in or undone
to stays, and the sources are built again only if they or the compiler changed.
Tokens end with the server. Add an editor by its old name to give it a new one
for the copy that it has. [macos/recovery](../recovery) kills the server in all
of this.

An editor's status also lists notices: what another editor's last successful
build changed that the editor's own changed declarations use, as `body`,
`contract`, `signature` or `type`, with the new header for the last three. Text
that never built is not shown to anyone else. The reading is textual and covers
crate-root declarations only. `test_notices.py` checks a function and its caller.

`python3 -B macos/page/test_editors.py` drives the owner's page in Chrome and
the editor's calls, with a concurrent save.

Adding an editor confines the program from then on, since staging runs its
migration. This limits what the token can do, not what a process with access to
your files can: run an editor that can't read this database or your page. The
compiler runs unconfined on the editor's source, and `include_str!` there can
read any file you can.

## A trial of several editors, gated on a proof

A project with a `proof.crates` manifest gets a trial: each editor build is
merged with the others' onto the active version's source and the manifest is
checked with the [hosted proof driver](../package/dev/host/README.md). A newer
build cancels the running proof. An editor whose change does not merge or fails
the proof is left out. The owner activates exactly one proved revision; nothing
is activated while it is proving.

`python3 -B macos/page/test_compose.py` runs this on [proved/](proved), where
the rules carry contracts and one editor breaks one. It needs the hosted
compiler in `RATTLE_PREFIX` and Python 3.11.

What is proved is the crates that `proof.crates` names, not the page shell
around them. The verdict is on their MIR; the program that runs is built from
the same source by the ordinary unproved build.

## Private values

`Private` in [demo/page/lib.rt](demo/page/lib.rt) wraps text whose field no other
module can read: `map` and `join` give Private again, and `secret!` is the only
way onto the page. The server sends "[private]" instead, until that viewing
session asks with "Show". A session is one loaded document: a reload, closing
it, or 30 seconds of silence end it and its disclosures. The server no longer
sends the state to the page. See [demo/private.rt](demo/private.rt) and
`test_private.py`.

This keeps a program from showing such text by accident, not on purpose: the
function given to `map` sees it and could print it elsewhere. The program's
output, the database and the journal hold it in clear, and the source view shows
literals written in the source.

## From an address in a running program

`resolve.py record PREFIX PROJECT.crates RECORD` keeps the program it builds,
the ELF image of the same sources, their MIR and their text. `resolve.py attach
RECORD` starts that program in probe mode ([loaded/](loaded) shows how a program
offers it), takes its load address from `vmmap` and answers addresses: the
function, its MIR and its declaration, each line with where it came from. It
first compares the whole function in memory with the recorded bytes and refuses
other code. After an edit it shows the recorded revision and says so.

`python3 -B macos/page/test_resolve.py` (needs Node) runs this and the refusal
of another build of the same program.

The MIR and source are per function, not per instruction: the compiler writes no
line data, so the declaration is found by name, at the crate root only. Library
functions, and functions whose system calls the Mac linker rewrote, are not
resolved. The program reads its own memory for the check, so this trusts it.

Limits: one owner and trusted programs only. The token is in the URL, so anyone
who can read this user's screen or browser history during the run has it. Other
processes of the same user can read the database. The build is unproved.
