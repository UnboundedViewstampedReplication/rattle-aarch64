# How long a click waits during a swap

[measure.py](measure.py) clicks at a running program while it is swapped, undone or
restarted, and gives the longest wait of a click, the time of the whole change and the
number of clicks answered. It does so for the two hosts that keep a program's state:

* the [live page](../page/README.md), which has one state for the whole program, over HTTP
* the [keyed store](../keyed/README.md), which has a state per key

The program, [orders.rt](orders.rt), keeps 10, 1,000 or 20,000 orders. The edit splits a
name in two, so every order changes its shape. This follows the
[measurement](https://github.com/punnerud/rattle-mpe/blob/34685c235cdf5c1be1d395e260a3e2988b57c8e2/rattle/tools/trace-back/README.md#L204-L224)
of punnerud/rattle-mpe, whose client also clicks on order after order with 1 ms between.

```sh
python3 -B macos/pauses/measure.py run --native "$RATTLE_PREFIX" --rounds 5 --seconds 5 --out RUNS.jsonl
python3 -B macos/pauses/measure.py table RUNS.jsonl
python3 -B macos/pauses/test_measure.py   # short runs with rustc's programs
```

In the runs below, each had a new database and lasted 5 seconds from the change on. Compiling is not in it. An
undo starts with every order in the new shape. A restart ends the host, starts it again and
activates the new program before it answers. Clicks made meanwhile wait for that. After each
run, every click answered has to be in the database once, and every order in the shape of
the version that wrote it.

## Results

Taken on 28 December 2026 on two of GitHub's virtual Macs (`macos-26`, Apple M1, 3 cores,
7 GB) with programs from Rattle's baseline compiler. Each number is the median of three
runs with the range in brackets. All 460 runs are in [results](results), and every one
passed the check after it.

**Longest wait of a click with one client, in ms:**

| Host, orders | No swap | Swap | Undo | Restart |
|---|---:|---:|---:|---:|
| Page, 10 | 44 (40 to 125) | 41 (24 to 54) | 55 (45 to 61) | 278 (200 to 354) |
| Page, 1,000 | 39 (37 to 47) | 56 (48 to 77) | 57 (51 to 87) | 197 (181 to 254) |
| Page, 20,000 | 157 (144 to 179) | 186 (171 to 209) | 265 (200 to 382) | 467 (342 to 492) |
| Keyed store, 10 | 14 (12 to 20) | 26 (20 to 42) | 27 (21 to 29) | 186 (170 to 196) |
| Keyed store, 1,000 | 24 (17 to 26) | 38 (30 to 103) | 33 (30 to 50) | 305 (127 to 389) |
| Keyed store, 20,000 | 23 (13 to 50) | 30 (28 to 34) | 58 (24 to 59) | 260 (177 to 288) |
| Keyed store, 20,000 of 4 MiB | 18 (16 to 24) | 33 (32 to 41) | 27 (17 to 50) | 206 (189 to 207) |

**The whole change in ms, and clicks answered in 5 seconds, one client, medians:**

| Host, orders | Swap | Undo | Restart | Clicks: no swap | swap | undo | restart |
|---|---:|---:|---:|---:|---:|---:|---:|
| Page, 10 | 11 | 22 | 246 | 150 | 152 | 147 | 129 |
| Page, 1,000 | 19 | 27 | 179 | 140 | 148 | 132 | 141 |
| Page, 20,000 | 118 | 131 | 345 | 41 | 46 | 44 | 39 |
| Keyed store, 10 | 7 | 2 | 166 | 296 | 270 | 296 | 267 |
| Keyed store, 1,000 | 7 | 2 | 261 | 269 | 169 | 209 | 162 |
| Keyed store, 20,000 | 3 | 2 | 238 | 272 | 206 | 190 | 211 |
| Keyed store, 20,000 of 4 MiB | 4 | 10 | 199 | 286 | 200 | 207 | 180 |

In both tables the restarts come from the second Mac, after the changes below, and the
rest from the first Mac, before them. The first was quiet (load 0.8 to 3.9). The second
had just started, and its load fell from 60 to 3 during the runs. There the longest waits
without a restart were higher and less even, for example 110 ms (59 to 203) for a swap in
the keyed store with 20,000 orders, against 42 ms (29 to 50) without one.

* **Page:** each click reads and writes the state of all orders, which takes about 117 ms
  at 20,000 orders without any swap. A swap migrates them all in one step of about the same
  length, so the longest wait typically grows by about one step or less. The page refuses the state of 4 MiB,
  since its limit is 1 MiB.
* **Keyed store:** a swap only changes the current version, whatever the number of orders.
  An order migrates at its next click, which then runs two processes. That is why fewer
  clicks fit into the 5 seconds after a swap or an undo.
* **Moving every order:** the store does not do this by itself. With four more clients that
  ask for each order once after the swap, all had moved after 0.1 s (10 orders), 11 s
  (1,000), 232 s (20,000) and 197 s (20,000 of 4 MiB). The longest wait of a click meanwhile
  was 0.06, 0.13, 1.2 and 1.2 s. The last two are one run each.

Punnerud gives, for 20,000 units of 4 MiB on a busy Mac, 1 to 6 ms without a swap, 7 to
179 ms during a live swap that moves every unit in 10 to 63 s, 34 to 90 ms during an undo,
and 3.3 to 13.2 s for a stop with a dump and a load. The two compare only roughly. Those
clicks run inside a process that goes on, while ours each start a process and are on the
disk when they are answered. A restart here has no dump to load, since the state is
already in the database.

## What it found

* **Several clients waited for seconds, with or without a swap.** SQLite waits for its lock
  by sleeping between tries, so one client can lose again and again. Up to 3.8 s were seen
  on the page. Each host now has a lock of its own in front of it. The longest waits with
  four clients on the second Mac, in ms, over eight runs each (two of each way, in the
  order old, new, new, old):

  | Host, orders | Before | After | Clicks before | after |
  |---|---:|---:|---:|---:|
  | Page, 10 | 1,201 (829 to 1,663) | 221 (146 to 1,270) | 220 | 230 |
  | Page, 1,000 | 1,520 (987 to 3,065) | 209 (138 to 1,097) | 196 | 200 |
  | Page, 20,000 | 2,030 (1,537 to 3,446) | 488 (364 to 602) | 56 | 60 |
  | Keyed store, 10 | 332 (269 to 896) | 79 (37 to 174) | 484 | 809 |
  | Keyed store, 1,000 | 403 (262 to 561) | 117 (50 to 191) | 394 | 543 |
  | Keyed store, 20,000 | 377 (210 to 710) | 118 (46 to 231) | 422 | 540 |
  | Keyed store, 20,000 of 4 MiB | 349 (217 to 830) | 146 (43 to 257) | 422 | 536 |

  On the page the median wait went up, from 54 to 75 ms at 10 orders and from 205 to 332 ms
  at 20,000, because the clients now take turns.
* **A restart took 35 s on two of three Macs.** Python's `HTTPServer` looks up the name of
  127.0.0.1 when it starts. The hosts don't use that name and no longer ask for it, and
  their restarts took 0.13 to 0.91 s afterwards. The lookup is the likely cause and not a
  proved one: the only Mac on which it was timed by itself was a fast one.
* **"Text file busy" on Linux.** With several clients, a click could fail because another
  thread's child still had the new program open for writing. It is now tried again.
* **The page's journal grows by about 1.45 MB with each click at 20,000 orders.** It keeps
  the state before and after each of the last 10,000 steps, so a full one would take about
  14.5 GB. That is computed from the growth in these runs and has not been run.

## Limits

* Three runs of each kind on virtual, shared machines show the size of a wait, and no
  small differences. A process that did nothing also woke up to 0.31 s late there, usually
  21 to 25 ms.
* Five more rounds that start only at a load below 4 (`--quiet`) were asked for twice, and
  GitHub had no Mac free. So no table has the first three columns after the changes on a
  quiet machine.
* The clicks come from the same machine as the host.
