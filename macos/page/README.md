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
