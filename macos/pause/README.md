# How long requests wait while the program is replaced

```sh
python3 -B macos/pause/measure.py /path/to/rattle
```

Four clients send 60 actions to one host over [live.py](../live.py)'s saved
state, a list of 10 or of 20,000 counters. Halfway through, nothing happens, the
next version is swapped in, the last swap is undone, or the host is stopped and
a new one started with the next version. Every run requires all 60 actions to be
answered and to show in the final state. The last run plants a migration that
sleeps 20 s and requires it to show in the swap and in the longest wait. A
migration over 30 s does worse than delay: live.py's database timeout is 30 s,
and with a planted 60 s migration 7 of 60 actions failed with "database is
locked".

One run on macOS 27.3, M2 Max, with the machine heavily overloaded (load about
230 on 12 processors). Seconds.

| counters | mode | done | total | longest wait | median wait | the change itself |
|---:|---|---:|---:|---:|---:|---:|
| 10 | none | 60 | 8.0 | 7.9 | 0.12 | |
| 10 | swap | 60 | 11.0 | 5.5 | 0.16 | 3.1 |
| 10 | undo | 60 | 26.6 | 18.6 | 0.36 | 0.2 |
| 10 | restart | 60 | 20.4 | 14.6 | 0.15 | 0.6 |
| 20,000 | none | 60 | 14.4 | 6.6 | 0.24 | |
| 20,000 | swap | 60 | 11.4 | 5.8 | 0.20 | 4.2 |
| 20,000 | undo | 60 | 37.1 | 24.6 | 0.57 | 22.1 |
| 20,000 | restart | 60 | 41.0 | 25.7 | 0.51 | 6.6 |

Limits. At this load the longest waits are mostly the machine's: the runs with
no change show 7 to 8 s. The table does not rank the modes and has to be
measured again on a quiet machine. Each action starts the program as a process,
and a swap migrates the whole state while the database is locked. A host with
one state per key ([keyed](../keyed)) is not measured here.
