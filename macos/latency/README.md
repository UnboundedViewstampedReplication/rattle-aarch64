# Time from an edit to a running program

[latency.py](latency.py) edits one line of a program, has it built again and runs the result. It takes the time and
the processor time of each step, on Apple Silicon and on ARM64 Linux. All builds are **unproved**.

It needs Python 3.11 or later, rustc, SQLite's library, a new report, a trusted full `rattle` for the machine and the
library sources that match it. A Mac also needs the Xcode command line tools.

```sh
python3 -B macos/latency/test_latency.py
python3 -B macos/latency/latency.py "$RATTLE" --library "$LIBRARY" -o report.json
```

## The programs and the edits

| Program | Crates | Lines | What it does |
|---|---|---|---|
| [router](router/main.rs) | `routes`, app | 494 | Reads requests from its input and finds a page for each |
| [notes](notes/main.rs) | `sqlite`, app | 343 | Keeps notes in an SQLite database in memory, through C calls |

Each crate has five edits: a function's body, a constant, a longer text, a condition or a generic function, and a
closure, a query or a type's layout. Every edit changes one line, comes on top of the one before and changes what the
program prints. They are in `WORKLOADS` in [latency.py](latency.py).

## The configurations

| Name | What builds | What is there before the edit |
|---|---|---|
| `cold` | a new process | nothing: the library is compiled from source too |
| `prebuilt` | a new process | the library's compiled files |
| `warm` | a new process for each step | also the crates that the edit doesn't reach |
| `session source` | `rattle build --incremental`, which stays | its last program, with the library read from source |
| `session prebuilt` | the same | its last program, with the library's compiled files |

`quick` is the compiler's default level, and `baseline` its simplest generator. The router's `warm` is
[build.py](../bootstrap/build.py) with `--cache`, which has only the baseline.

`rattle build` refuses a program that calls C, and so does a session: "the program calls foreign code through
`sqlite3_open_v2`, so it needs an `--image`", an option that `build` doesn't take. So **the notes have no session**. The
script runs the compiler's steps for them, and the C linker.

A session can't write a Mac program. On a Mac it writes the one for Linux, and the kit's linker makes a signed Mac
program of it, as after every other build of the router here.

## What is checked

The clock starts just before the edited file is renamed into place and stops when the new program has ended. After
that, each program has to print exactly what rustc's program prints for the same sources. That differs from the output
before the edit, so an old program can't pass. A Mac program also needs a valid signature, a Linux one has to be an
ARM64 ELF, and the notes have to load SQLite. One wrong result fails its whole configuration.

## Results

**With a compiler that was built with O3, a session on ARM64 Linux has the edited router ready in 4.4 ms**, and a new
process with a compiled library in 22 ms. The notes take 78 ms, step by step. The Mac kit's compiler was built with the
baseline generator, which made the same compiler 8 to 46 times slower on Linux. With it, the router is ready in 155 ms on
the Mac, and the notes in 1.2 s.

Times are in milliseconds from the edit until the new program can start: the median of all edits, with the least and
the most. "First" is the first build. For the app's edits, "Processor" is the processor time of everything, and
"Run" the time that the new program then took. `cold` and `session source` ran once, `cold` only with the app's edits.
The others ran in three rounds, so with 15 edits for each crate. Every output was right.

### ARM64 Linux, compiler built with O3

| Configuration | First | Edit in the app | Edit in its dependency | Processor | Run | Bytes |
|---|---:|---:|---:|---:|---:|---:|
| router cold quick | 478 | 476 (471–477) |  | 1,246 | 0.6 | 367,072 |
| router cold baseline | 501 | 502 (496–529) |  | 1,341 | 2.5 | 1,020,496 |
| router prebuilt quick | 21.9 (21.3–22.5) | 21.9 (21.1–23.4) | 22.2 (21.5–25.3) | 42.3 | 0.6 | 378,088 |
| router prebuilt baseline | 16.6 (16.5–17.0) | 17.0 (16.4–17.2) | 17.1 (16.7–17.7) | 29.7 | 2.2 | 1,020,496 |
| router warm cache | 523 (523–526) | 438 (434–441) | 524 (519–711) | 403 | 2.4 | 1,020,496 |
| router session source quick | 646 | 5.3 (3.3–40.5) | 32.9 (1.8–38.1) | 8.7 | 0.7 | 18,632,808 |
| router session source baseline | 597 | 2.1 (1.8–44.8) | 31.5 (1.7–34.5) | 6.1 | 2.6 | 19,171,000 |
| router session prebuilt quick | 73.3 (70.9–75.3) | 4.4 (2.7–5.0) | 4.4 (1.3–11.2) | 5.4 | 0.8 | 18,632,808 |
| router session prebuilt baseline | 58.5 (57.2–63.3) | 1.4 (1.1–3.1) | 2.6 (1.0–5.0) | 4.0 | 2.4 | 19,171,000 |
| notes cold quick | 2,466 | 2,468 (2,445–2,542) |  | 3,823 | 1.5 | 619,024 |
| notes cold baseline | 2,380 | 2,379 (2,333–2,492) |  | 3,630 | 2.1 | 1,090,048 |
| notes prebuilt quick | 109 (106–109) | 107 (105–178) | 106 (104–112) | 165 | 1.5 | 619,024 |
| notes prebuilt baseline | 101 (101–104) | 102 (100–104) | 101 (98.8–107) | 153 | 2.1 | 1,090,048 |
| notes warm quick | 106 (104–107) | 78.0 (76.6–81.3) | 94.4 (91.8–122) | 129 | 1.5 | 619,024 |
| notes warm baseline | 105 (97.5–125) | 76.4 (73.6–93.5) | 90.2 (88.2–93.0) | 126 | 2.6 | 1,090,048 |

[results/linux.json](results/linux.json) has every edit. The machine is one of GitHub's, with 4 processors and
Linux 7.0. The [workflow](../../.github/workflows/edit-latency.yml) built the compiler from revision 770aa00d2713, as
stage 4 of [bootstrap.sh](../../rattle/bootstrap.sh).

### ARM64 Linux, the same compiler built with the baseline

| Configuration | First | Edit in the app | Edit in its dependency | Processor | Run | Bytes |
|---|---:|---:|---:|---:|---:|---:|
| router cold quick | 21,962 | 21,921 (21,846–21,985) |  | 59,170 | 0.7 | 367,072 |
| router cold baseline | 22,264 | 22,285 (22,231–22,307) |  | 61,800 | 2.3 | 1,020,496 |
| router prebuilt quick | 721 (720–724) | 723 (720–733) | 723 (721–725) | 1,537 | 0.6 | 378,088 |
| router prebuilt baseline | 470 (469–474) | 467 (464–472) | 468 (465–491) | 777 | 2.2 | 1,020,496 |
| router warm cache | 6,084 (6,053–6,093) | 3,433 (3,375–3,444) | 6,099 (6,089–6,183) | 3,332 | 2.4 | 1,020,496 |
| router session source quick | 28,770 | 188 (95.3–702) | 481 (23.3–693) | 267 | 1.0 | 18,632,808 |
| router session source baseline | 25,575 | 28.0 (26.0–653) | 439 (19.0–527) | 41.7 | 2.5 | 19,171,000 |
| router session prebuilt quick | 1,735 (1,735–1,744) | 186 (93.1–189) | 131 (20.8–329) | 189 | 1.0 | 18,632,808 |
| router session prebuilt baseline | 1,260 (1,257–1,260) | 26.0 (23.3–75.9) | 61.3 (16.6–119) | 30.5 | 2.5 | 19,171,000 |
| notes cold quick | 94,107 | 94,199 (94,161–94,269) |  | 158,099 | 1.9 | 619,024 |
| notes cold baseline | 88,861 | 88,756 (88,697–88,836) |  | 147,021 | 2.1 | 1,090,048 |
| notes prebuilt quick | 1,892 (1,890–1,921) | 1,891 (1,877–1,912) | 1,898 (1,890–1,926) | 3,458 | 1.6 | 619,024 |
| notes prebuilt baseline | 1,788 (1,783–1,840) | 1,782 (1,768–1,803) | 1,788 (1,778–1,822) | 3,221 | 2.3 | 1,090,048 |
| notes warm quick | 1,899 (1,883–1,908) | 1,525 (1,514–1,535) | 1,886 (1,871–1,901) | 2,953 | 1.5 | 619,024 |
| notes warm baseline | 1,777 (1,772–1,788) | 1,477 (1,470–1,491) | 1,769 (1,766–1,797) | 2,861 | 2.1 | 1,090,048 |

[results/linux-baseline.json](results/linux-baseline.json), from stage 2 on the same machine.

### Mac, compiler built with the baseline

| Configuration | First | Edit in the app | Edit in its dependency | Processor | Run | Bytes |
|---|---:|---:|---:|---:|---:|---:|
| router cold quick | 11,485 | 11,493 (11,273–11,552) |  | 44,417 | 172 | 420,924 |
| router cold baseline | 13,387 | 11,195 (9,541–12,109) |  | 45,311 | 174 | 949,308 |
| router prebuilt quick | 423 (420–426) | 425 (418–430) | 427 (422–432) | 1,078 | 70.6 | 420,924 |
| router prebuilt baseline | 271 (271–272) | 270 (267–285) | 270 (267–313) | 497 | 73.9 | 949,308 |
| router warm cache | 4,759 (4,525–4,820) | 3,058 (2,997–3,223) | 4,599 (4,511–4,753) | 2,025 | 95.9 | 949,308 |
| router session source quick | 13,191 | 155 (99.1–405) | 296 (57.2–394) | 215 | 256 | 14,802,876 |
| router session source baseline | 11,662 | 61.6 (59.5–378) | 273 (57.0–288) | 86.3 | 244 | 15,199,164 |
| router session prebuilt quick | 959 (949–1,002) | 155 (98.3–181) | 126 (55.4–224) | 161 | 138 | 14,802,876 |
| router session prebuilt baseline | 641 (640–661) | 61.1 (58.6–88.0) | 80.9 (55.6–107) | 69.1 | 127 | 15,199,164 |
| notes cold quick | 48,443 | 48,011 (47,829–52,649) |  | 103,816 | 195 | 505,352 |
| notes cold baseline | 53,261 | 47,027 (45,596–49,819) |  | 96,182 | 175 | 819,080 |
| notes prebuilt quick | 1,410 (1,385–1,550) | 1,421 (1,392–1,793) | 1,407 (1,391–1,470) | 2,953 | 74.7 | 505,352 |
| notes prebuilt baseline | 1,413 (1,386–1,444) | 1,425 (1,392–1,552) | 1,497 (1,411–1,963) | 2,750 | 70.6 | 819,080 |
| notes warm quick | 1,657 (1,637–1,785) | 1,195 (1,178–1,647) | 1,498 (1,411–1,970) | 2,574 | 69.2 | 505,352 |
| notes warm baseline | 1,547 (1,403–1,862) | 1,232 (1,203–1,393) | 1,450 (1,388–1,650) | 2,530 | 79.3 | 819,080 |

[results/mac.json](results/mac.json). The machine is an M2 Max with macOS 27.3. Other work kept it busy, with a load of
9 to 23 on its 12 processors, so a quiet one is faster. `rattle-host` is from the published kit 0.3.0. Its sources are
those of the Linux compiler above, but for the part that writes Mac programs.

## What the numbers say

These are for the compiler that was built with O3, on Linux, at the default level.

* A session took 4.4 ms where a new process took 22 ms. With the library from source, its edits of a constant, and
  the dependency's text and layout edits, took 33 to 41 ms, and the other six at most 10 ms.
* A new process took 22 ms with a compiled library and 476 ms with one from source.
* `build.py --cache` took 438 ms, although it keeps the crates that didn't change, and `rattle build --baseline` 17 ms
  with a compiled library. The cache copies and hashes the compiler and the library again for each build.
* An edit in the notes' dependency costs 16 ms more than one in the app, since both crates are compiled then.
* The link takes 58 of the notes' 78 ms. On the Mac it takes 0.9 of 1.2 s. Apple's assembler and linker run there.

Another port's [timings](https://github.com/xymoxy/rattle/blob/35ec6e7190974e0bff0e7839f638e1b4d9e02a2b/docs/pr-arm64-incremental.md#L58-L68)
of five edits in a session give 22.6 ms for a router of 733 lines and 54.0 ms for SQLite notes of 509 lines on ARM64
Linux, and 63.9 ms for the router on a Mac. Its programs, machines and way of measuring differ from these, so the two
can't rank the compilers. It does have a session for its SQLite program, on Linux.

## Limits

* The two platforms' times don't compare the machines, because their compilers were built at different levels.
* `Run` on a Mac is probably mostly the system's check of a new file, as the same program takes less than 3 ms on Linux. A
  session's program has 15 to 19 MB, because it keeps room for later edits, and takes a Mac longer to start.
* The programs are small, and there is one of each kind.
