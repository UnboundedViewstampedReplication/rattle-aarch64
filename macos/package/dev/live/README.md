# Live Rattle on Mac

Use a developer installation on Apple Silicon with macOS 26 or newer,
Python 3.9 or later and Xcode Command Line Tools. The AppKit window needs a
logged-in Mac desktop. Commands below work outside a source checkout.

## Play and edit

```sh
rattle-live new counter
cd counter
rattle-live
```

The last command starts the native watcher, builds `main.rt` and opens
the AppKit score keeper. Click **Win**. The score rises to 10 and the
source pane selects the Win branch. **Lose** and **Reset** run their own
actions and select their branches. **Source** refreshes the view and
selects Win without playing. Each click reads the active revision.
Closing the window stops the watcher.

Keep the window open. Save a copy of `main.rt` as `original.txt`. Edit the
Win branch in `main.rt` to call `score.saturating_add(AWARD + 10)`. In
the same save, change `println!("{next}");` to `println!("[{next}]");`.
Wait for the next `activated` event in the terminal. Click **Win** again.
The score should reach 30 and the edited branch should be selected.
Close the window, then run

```sh
rattle-live status --show-state
rattle-live undo
rattle-live status --show-state
cp original.txt main.rt
rattle-trace app main.rt
```

The first status shows `[30]`. Undo restores the previous executable and
migrates the current state back to `30`. Restore the matching source
explicitly, as shown above. A further win gives 40.

Use `rattle-live app main.rt` or `rattle-trace app main.rt` to open the
window on an existing live session without starting a watcher. For a CLI
only session, run `rattle-live watch --installed main.rt` and send actions
from the same directory using `rattle-live send win`.

## Try a live page

This needs a kit built with the web host. The 0.4.2 release predates it.

```sh
rattle-live new --web count-page
cd count-page
rattle-live web --confine
```

Open the printed address in your browser. Keep it private. Anyone with
that address on this Mac can control the session. Use trusted code only.
A save can run the program without checking proofs.

Click **source** beside **Add 10** to see where the button came from in
`widgets/lib.rt`. Click **Add 10**. In `main.rt`, change `STEP` from 10 to
7 and save. When the button says **Add 7**, reload the page. The count
should still be 10. Click **Add 7** to reach 17. Click **Undo swap** and
then **Add 10** to reach 27. Undo restores the previous program and
keeps the count. The file on disk still says 7.

Press Control+C in the terminal to stop the server. For your own project,
pass the main file or crate manifest to `rattle-live web`. The default is
`app.crates`. See [the page guide](../../../page/README.md) for source
marks, timed actions and editor copies.

## Confine each version

Add `--confine` to the first command on a database, as in
`rattle-live --confine build --installed main.rt`, `macos/live.py --confine` or
`macos/page/serve.py --confine`. From then on every action, migration, trial and
undo of every session in that database runs under `sandbox-exec` with the
deny-by-default [profile](../../../trials/restrict.sb), with an empty
environment: no network, no private files, no file writes, no child processes.
State still goes in and out through standard input and output. If the policy
can't be applied, nothing runs. The build itself is not confined, and neither
is a watcher or a page server.

`RATTLE_PREFIX=/path/to/rattle python3 -B macos/test_confine.py` checks a
program that tries all four, against the same program unconfined. It is a test
of one profile on one system version, and `sandbox-exec` is deprecated by Apple.

## How the buttons find their source

The app associates each button with its matching branch by convention.
Keep a single unconditional top-level `main`. Keep the scaffold's
`let action = std::env::args().nth(1).unwrap();` and
`let next = match action.as_str() {` at the outermost level of the
function. These must be the only two uses of `action`. Give each of
`"win"`, `"lose"`, `"reset"` and `"migrate"` one line with an expression
and a trailing comma. Use simple identifiers, decimal numbers, arithmetic
or method calls as in the example. Keep the final `_ => return 2,` line.
The score view displays a number or a single-element array.

The app checks the source fingerprint against the active revision. It uses
the actual source offsets of the selected branch, skipping comments,
strings and nested groups. It refuses stale or unsupported mappings.
This is source navigation in a supported app. It does not derive arbitrary
Rattle statement locations from debug data. For other programs use the live CLI.
For a textual lookup use `rattle-trace source main.rt main`.

Use trusted local code and databases only. The baseline compiler skips
proofs. Each action starts a fresh executable. SQLite keeps unencrypted
state and up to eight program revisions in the working directory. Undo
cannot reverse external effects. Stop the watcher before undo. If a
revision changes during a click, check state before repeating an action.

## What triggers a reload

The watcher hashes the source, the `.rt`, `.rs` and `.crates` files below its
directory, and every file below that directory which one of them names in
`include_str!`, including one that doesn't exist yet. Only a literal path
with no comment inside the macro call is followed. To check an edit of an
included file with an installed native kit, run

```sh
RATTLE_LIVE_NATIVE="$PREFIX" python3 -B macos/test_live.py LiveTests.test_watch_rebuilds_included_text
```

## Packaging and acceptance

From the repository root, stage into a fresh baseline preview. Existing
identical shared files can be reused. Include both new commands in PATH.

```sh
python3 -IB macos/package/dev/live/stage.py . "$PREFIX"
python3 -IB macos/package/dev/live/smoke.py "$PREFIX"
```

The smoke test copies the prefix, moves it and invokes relative command
symlinks from a new project with PYTHONPATH cleared. It uses
`--check-click win` to trigger real AppKit buttons without displaying a
window. The check compares the actual text selection, source hash, active
revision and score before and after reload, migration and rollback.
Score clicks change the test database. It also checks a failed edit,
stale action refusal, an independent LLVM step, a C probe with Apple DWARF,
an offline source page and a differing observation. The C probe only
attributes its own marked events.

To exercise the browser starter in a fresh directory, use headless Google
Chrome. Set `CHROME` to the browser executable if installed elsewhere.

```sh
python3 -IB macos/package/dev/live/web_smoke.py "$PREFIX"
```

On Macs configured for Safari automation, exercise the same source button,
edit, reload and undo in a separate Safari window. The count should move
from 0 to 10 to 17 to 27. The Safari test activates visible buttons through
the DOM. Chrome checks mouse clicks. Neither changes Safari preferences.

```sh
python3 -IB macos/package/dev/live/web_smoke.py --safari "$PREFIX"
```
