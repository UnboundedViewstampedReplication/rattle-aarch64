# Killing the live hosts

The [page server](../page/README.md) and the [keyed store](../keyed/README.md)
answer an input, a save, a build, a swap or a payment when it is done. check.py
kills them with SIGKILL, starts them again and compares what they hold with what
they had answered: every acknowledged one is there once, an unanswered one at
most once, and a refused one not at all.

```sh
export RATTLE_PREFIX=/path/to/rattle   # an installation or bootstrap prefix
python3 -B macos/recovery/check.py sweep
python3 -B macos/recovery/check.py storm --kills 40 --slow 50000
python3 -B macos/recovery/check.py storm --kills 40 --slow 1000 --stalled 1500000 --every 40
```

* `sweep` takes 14 phases one by one. A library inserted into the host
  ([storage.c](storage.c)) counts its calls that change a file, and each run dies
  before another one of them. Between two such calls a kill leaves the same files,
  so this covers every place in a phase (of a row of writes to one file only the
  first, middle and last). In phases that read sources, the host is also stopped
  at each call while the owner and an editor save.
* `storm` lets eleven clients work at once (inputs, payments, the owner's saves,
  swaps, undos and keeps, two editors, a dispatcher, version switches) and kills
  the host at random moments, sometimes again while it starts. With `--slow` each
  sync takes up to that many microseconds and another call a tenth. With
  `--stalled` one sync in `--every` takes longer than the hosts wait for a lock,
  which is cut from 30 seconds to one for this.

After each start the check reads the log of inputs that the program itself keeps,
the versions and their sources, the history, the journal (which has to replay),
the owner's and the editors' files, the effects and the receipts. It repeats only
what is missing, decides effects in review by looking at the receipts, and at the
end expects one receipt for each payment. `--macos DIR` tests another checkout.

## Results

On an M2 Max with macOS 27.3, busy with other work (load 110 to 245), on 28
December 2026:

| | kills | stops while others saved | losses and duplicates |
|---|---:|---:|---:|
| `sweep` | 335 | 106 | 0 |
| `sweep` on main before these fixes (a43989e25) | 540 | 233 | 2,691 |
| `storm`, six runs of 15 kills | 90 | | 0 |

The storms had 849 acknowledged inputs, 2,347 payments, 32 keeps and 21 swaps,
and 34 more kills while the hosts were starting. Two ran on plain storage, one
with `--slow 50000`, one with `--slow 1000 --stalled 1500000 --every 40`, and two
with `--pause 4`, of which one with `--slow 5000`. In the first four the owner
saves several times a second, so few keeps and swaps came to an answer.

The sweep reads each run after two starts, so one cause can count twice. On main
it found no lost or repeated input, payment or receipt, but these:

* 1,278 times an editor could not come back after a restart.
* 1,255 times the restart activated the owner's old source again, which undid a
  swap or an undo and added a version.
* 72 versions lacked the sources that they were built from.
* 30 changes of an editor were kept by halves, and 22 kept ones were gone.
* 18 copies of an editor were lost while they were made.
* 16 saves of the owner's during a keep were lost.

Other faults needed slow storage or a refused write, and were found by hand or by
the storms in development: a request answered as refused although it was done,
and a receipt sent again after its confirmation had failed
([test_effects.py](../keyed/test_effects.py)).

## What it does not show

* A kill leaves what the system has already taken. A power cut or a crash of
  macOS can lose more, and nothing here tests that.
* Random kills cover some orders of concurrent work, not all. Only the owner's
  and an editor's saves are tried at every call.
* The program, app/, is a real Rattle program and every action runs it confined.
  Its builds are copies of eight programs compiled before, so no kill hits a
  running compiler.
* No kill hits the proof of a trial or the owner's approval of one
  ([compose.py](../page/compose.py)). Its build is stored as any other is.
* An owner's editor that saves an old buffer over a kept change removes it, as
  with any other tool that writes the file.
* A keep takes an editor's copy as it is at that moment. If the editor has saved
  only one of two files of a change by then, the owner gets that half, and the
  rest with the next keep. `storm` therefore never keeps while that editor saves.
* After a restart an editor gets no notices about another's build from before.

[macos/stress](../stress/README.md) also kills a keyed host, at seven named
points and with a delay in every transaction.
