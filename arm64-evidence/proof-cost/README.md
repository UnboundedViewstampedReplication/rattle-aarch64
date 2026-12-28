# What a proof costs, on macOS and on Linux

[proof_cost.py](../proof_cost.py) runs the proof commands of the Mac package's driver one at a time, on either host,
and records by stage the wall time, the peak resident memory, the disk space used and the checker's threads.
`compare` sets two records side by side and refuses if their inputs differ:

```sh
python3 -B arm64-evidence/proof_cost.py compare arm64-evidence/proof-cost/mac-cold.json arm64-evidence/proof-cost/linux-cold.json
```

The stages are **logic** (the logic libraries), **library** (the standard library's crates) and **program** (the
program's theorem and verdict).

## Same inputs on both hosts

[app.crates](../../macos/package/dev/host/project-example), a program with a proof of its own that needs `core`
alone, with the logic and library of the compiler's revision `7114c550`. Both hosts gave the same MIR. One M2 Max:
macOS 27.3 with 12 processors and 64 GiB, and Linux in a virtual machine on it with 12 processors and 31 GiB.
`cold` starts with no proof cache, `warm` with the one that the cold run left.

| | macOS cold | Linux cold | macOS warm | Linux warm |
|---|---|---|---|---|
| logic: wall time, s | 9 | 17 | 8 | 274 |
| library: wall time, s | 632 | 599 | reused | reused |
| program: wall time, s | 8 | 65 | 8 | 78 |
| whole run, s | 650 | 745 | 17 | 536 |
| logic: peak memory, GiB | 0.83 | 0.71 | 0.83 | 0.71 |
| library: peak memory, GiB | 9.18 | 8.32 | - | - |
| program: peak memory, GiB | 0.51 | 0.49 | 0.51 | 0.50 |
| disk space used, GiB | 3.44 | 3.44 | 1.46 | 1.46 |
| checker threads | 5 | 5 | 5 | 5 |
| load average before, after | 40, 19 | 12, 38 | 19, 17 | 53, 53 |

**The wall times do not compare the hosts.** Other builds ran on the machine throughout, and the same step took
8 s under one load and 274 s under another. Memory, disk space and the commands hardly depend on that.

## The whole standard library, macOS only

`hello.rt`, which needs `core` and `std` and so all seven crates, under a load average of 60 to 75:

| | cold | warm |
|---|---|---|
| library: commands, wall time | 28, 1794 s | all seven crates reused |
| whole run | 1840 s | 45 s |
| largest peak memory | 5.69 GiB | 0.96 GiB |
| disk space used | 6.72 GiB | 2.80 GiB |

A matching Linux record is missing. `compare` with [mac-full-cold.json](mac-full-cold.json) and a record of
other inputs says `refused: the two runs read different inputs`.

## To measure

```sh
python3 -B arm64-evidence/proof_cost.py run --compiler PREFIX/bin/rattle-host --share PREFIX/share/rattle \
    --cache EMPTY_PRIVATE_DIR --out NEW_DIR PROGRAM.rt
```

On Linux, SHARE is a copy of the same folder, and the compiler is one built from the same revision, with a copy of
`antt-core` beside it (the cache's key reads it).

## Limits

- Peak memory is that of the largest single command, as the system counts its resident set.
- Disk space is what the commands left in the output folder, and its size sampled twice a second. Files that the
  compiler made and removed between two samples are not seen.
- The system's file cache is not controlled.
- The threads are those that each command was given.
- One run of each. These are measurements, not proofs.
