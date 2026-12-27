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

Limits: one owner and trusted programs only. The token is in the URL, so anyone
who can read this user's screen or browser history during the run has it. Other
processes of the same user can read the database. The build is unproved.
