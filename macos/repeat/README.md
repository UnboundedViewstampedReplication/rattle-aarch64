# Repeat concurrent library programs

The library's own test programs that start threads, open sockets, wait for
signals or wake tasks run 100 times each, four at once. Each program's first
failure then runs again alone. It is a finite test. **No proof covers these
executables.**

```sh
python3 -B macos/repeat/build.py /path/to/rattle-host "$PWD/stress-programs"
python3 -B macos/repeat/stress.py stress-programs/macos --seed 25 --output stress.json
```

`build.py` needs Apple Silicon, the Xcode command line tools, rustc and a
trusted hosted compiler of this checkout's library, or the compiler's own
library sources in `--library`. It links with this checkout's Mac runtime. The
ELF files in `stress-programs/linux` run on ARM64 Linux with the same command
and Python 3.9 or later.

## The programs

| Programs | Generators | What a run has to give |
| --- | --- | --- |
| 58 of `rattle/tests` | Quick, O3 | The exit status and the output that upstream's `BUILD.bazel` names |
| [guest.rs](guest.rs) | Quick, O3, baseline | The lines that [expected.py](expected.py) works out for the seed |
| [signals.rt](signals.rt) | Quick, O3, baseline | The name of each signal that was sent, in order |

[programs.py](programs.py) takes every program of `library` and `programs` there
that needs only `std` and names a thread, a socket, `Signals` or a `Waker` in its
code, so none is picked by hand. `guest.rs` has a bounded queue, a ring of turns,
readers and a barrier, channels, parking, short threads, tasks on several
threads, TCP, UDP, Unix sockets and a pipe. The seed gives the number of threads,
the sizes and the data.

Three upstream programs ask for what only Linux has. On a Mac they have to repeat
the answers in [mac.json](mac.json), which also says why they differ.

## How it runs

* `--seed` gives the order of all runs and the seed of each run of our two
  programs. The report has both. Upstream's programs take no seed, so for them it
  only decides what runs beside them.
* Each process has 300 seconds. That is far more than any needs, so that a busy
  machine doesn't count as a failure. One that doesn't end is stopped, and the
  report keeps its processor time and what each of its threads waited for.
* A failure keeps its output. The first one of each program runs 20 times more
  with the same seed while no other program of the check runs.

## Results

The Mac runs are those of 30 December 2026 with the compiler, library and runtime of 0.4.0
(commit 5a723b4d9), seed 25 and four programs at once, on an M2 Max with macOS 27.3.
The Linux runs are of 27 December with seed 26, the library of commit 5f25ae8c6 and a
compiler built from 5ced2b3c5. Linux 7.0 ran in a container on the same Mac, without a
network.

| System | Runs | Passed | Longest run that passed |
| --- | --- | --- | --- |
| [macOS](results/macos.json) | 12,200 | 12,195 | 0.6 s |
| [ARM64 Linux](results/linux.json) | 12,200 | 12,200 | 6.7 s |

The five runs that failed are hangs of `guest.rs`, for the second reason below: in each one
that was sampled the main thread slept in the system's `read`. Alone, two of the three first ones
passed 20 of 20 times and one 19 of 20, with the same hang. The runs of 27 December, with the
runtime of 5f25ae8c6, had five such hangs too. [earlier.json](results/earlier.json) has the
failures of two runs of 12,200 before, with seed 25.

With 0.4.1 (commit 579d2d49d) on the same Mac and seed 25, 12,198 of 12,200 runs passed. One run of
`guest.rs` built by the baseline generator and one built by O3 didn't end after 300 seconds. Each then
passed 20 of 20 times alone. `results` doesn't keep this run, but its report has a sample of both: in
each, one thread slept in the system's `read`. `guest.rs` built with 0.4.0 has the same machine code
and data in every section. Only the source path, UUID, build ID and signature differ.

On 31 December we ran only these two programs with the released 0.4.1, four at once, until a run
passed 60 seconds. 6 of 1,205 runs hung. We looked at one of each generator before it was stopped. Its
output ended before the Unix sockets, one thread slept in `read`, both ends of the pair were still
open and connected, and no byte was waiting. That matches the macOS fault below. The same two-way
exchange in C, [two-way.c](two-way.c), stopped in each of 9 tries, after 145 to 7,229 rounds, with
every byte read and another `recv` seeing the end at once.

## What it found

**An empty receive didn't wait, now fixed.** `library/net/empty` failed in 121 of
its first 200 runs, and alone in 13 of 40. With no room in the buffer Linux still
waits for a datagram and uses it up. macOS returns 0 at once if none has arrived,
and the next receive then got the wrong one.
[net.h](../../rattle/compiler/backend/aarch64/macos/net.h) now receives into a spare
byte, and `test-net.c` beside it checks this. All 400 runs since then passed. A
program that was linked with an older runtime has to be linked again.

**A fault of macOS 27.3 that stays.** `guest.rs` hung in 6 of 900 runs. A `read`
from a Unix stream sometimes sleeps on after the other end's `shutdown`, though
every byte arrived and another `recv` sees the end at once.
[lost-end.c](lost-end.c) shows it without Rattle:

```sh
cc macos/repeat/lost-end.c -o lost-end && ./lost-end 45
```

In C it came after 2,800 to 830,000 rounds. It needs only one reader and one
`shutdown`. It wasn't seen when the reader called `poll` before each `read`
(227,141 rounds, and 599,238 of the two-way form), or with `close` in place of `shutdown` (471,996 rounds). In the
hung runs of `guest.rs` neither writer reported an error, and one thread slept in the
system's `read`. In the two that we looked at while they hung, no byte was waiting.
That fits this fault and nothing else that we know of, but we didn't watch the
kernel. The three rounds of 300 runs had 0, 1 and 5 hangs, and we don't know why the
number rose.

So `stress.py` can report a hang of `guest.rs` on a Mac without a fault of Rattle's.
The Mac runtime doesn't work around it, since that would cost every read another
system call.

## Limits

* Nothing here looks at every order in which threads can run. A rarer fault can
  stay unseen in 100 runs.
* The three programs of [mac.json](mac.json) are tested for repeating their answers.
  Whether the Mac layer should answer as Linux does there is another question.
* Only macOS 27.3 was tested. Baseline builds were tested with our two programs only.

## Test the check

```sh
python3 -B macos/repeat/test_stress.py -v
```

It runs small scripts and `guest.rs` as rustc builds it. The check has to find six
planted faults, such as a lost addition and a task that nobody wakes, a hang, a wrong
status, and a program that fails only beside another copy and passes alone. It needs
no Rattle compiler. The right guest may hang in up to three of its 40 runs on a Mac, for the fault of macOS
above, if the first of these then passes alone. Any other failure of it is an error.
