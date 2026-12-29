# The common set at two optimization levels on a Mac

[levels.py](levels.py) builds the 469 programs of the [common comparison
set](../../arm64-evidence/common/README.md) as signed Mac programs, once with the
baseline generator and once with O3, and compares each with what it does on
x86-64 Linux. All builds are **unproved**.

| Same as on Linux, of 469 | baseline | O3 |
|---|---:|---:|
| `declared`, raw | 463 | 463 |
| `declared`, normalized | 463 | 463 |
| `bare`, raw | 466 | 467 |
| `bare`, normalized | 466 | 467 |

This is one run on an Apple M2 Max with macOS 27.3, five times for each program,
level and way of running. All programs built, and none ran out of time. The same
means the same exit status or signal and the same bytes of stdout and stderr in
all five runs. `declared` runs a program as upstream's test does, and `bare`
without an argument, as Qubitpage does.

The two levels differ from each other in one program, `library/net/empty`, whose
result depends on timing. At O3 its five `bare` runs all happened to pass.

## Both sides from one commit

The numbers above set a Mac beside the frozen results of the set. For a paired
comparison, both sides build the programs of one commit with compilers of one
source revision. The workflow [linux-arm64.yml](../../.github/workflows/linux-arm64.yml)
does the x86-64 side on a GitHub machine with its choice `inventory` and keeps
the results as `intel-inventory`. The Mac side is the same three commands with
`levels.py` and the Mac compiler of that revision. Then
[pair.py](pair.py) `MAC INTEL pairs.tsv` writes each program's inputs, endings
and output digests of both sides, and why a side didn't build one. It refuses
other sources or other input bytes, and it plants one changed output to see that
it is reported.

Run on 29 December 2026 with both compilers of revision `7114c55084af`, x86-64
Linux 7.0.0 on a GitHub machine
([run 52372936067](https://github.com/parasxos/rattle-arm64/actions/runs/52372936067))
and the Mac of the numbers above. Both sides built all 469 programs at both
levels, strict O3 refused none, and no program differed between its five runs.
[results/pairs.tsv](results/pairs.tsv) has every program:

| Same on both, of 469 | baseline | O3 |
|---|---:|---:|
| `declared` | 464 | 464 |
| `bare` | 467 | 467 |

Of the five that differ, four are explained below, and the fifth,
`library/paths/attributes`, ended with 125 because the Mac runtime didn't answer `fchownat`. It answers it
now, and the program gives the Linux result. The table names the reason of each. The set leaves 42 programs out, which the table lists too.

## The panic conversion

Normalized differs from raw in one rule: exit status 101 counts as `SIGILL`. The
rule is there for ports whose runtime ends a panic with status 101, as
Qubitpage's does on macOS. **Here it changes no result.** A Rattle panic on the
Mac ends by `SIGILL` as on Linux, in all 40 programs that panic when run as
`declared` and all 50 when run `bare`. The two that overflow or abort end by
`SIGTRAP` on both.

Qubitpage [reports](https://github.com/qubitpage/rattle-windows/blob/31a6c67d5a6d033e9030105f54adb5ca9afe2735/docs/apple/TESTS.md#L5-L14)
464 of 466 at both levels, on an M4 with macOS 26. That number is normalized
and `bare`, and the names of its 466 programs aren't published, so it can't be
set against a number here one to one. The two that differ there also differ here.

## What differs from Linux

All five do so at both levels. The run of the first table, made before the runtime answered
`fchownat`, has a sixth: `library/paths/attributes`. A small program for each, with when to expect it, is in [mismatches](../mismatches/README.md).

| Program | On the Mac | Why |
|---|---|---|
| `library/net/options` | A multicast send fails, so three lines are missing | macOS answers `EADDRNOTAVAIL` if the socket is bound to 127.0.0.1 and has no `IP_MULTICAST_IF`. The same send from Python fails too. |
| `library/pointers/heap/rebuild` | The first line is `false`, not `true` | It asks whether most half megabytes of the heap are next to each other. The data in the blocks is right. |
| `library/net/empty` | Fails in some runs, by `SIGILL` | macOS answers a receive into an empty buffer at once if no datagram has arrived yet. A C program shows it too. [Pull request 44](https://github.com/parasxos/rattle-arm64/pull/44) changes the runtime for it, and isn't part of this run. |
| `library/io/extensions`, only `declared` | Prints 770 as the device number of `/dev/null`, not 259 | Each system has its own number |
| `library/paths/tree`, only `declared` | Exit 1, error 84 | It makes a file whose name is the byte `ff`. APFS refuses names that aren't UTF-8, from Python too. |

The last two panic before they test anything if they are run `bare`, on Linux
too, so that way of running hides them.

macOS refuses to limit a program's address space. Four programs ask for that:
`library/io/many_readers` and `library/pointers/heap/reclaimed`, `refused` and
`unclaimed`. They ran without the limit and gave the same results, but don't
test there what they are for.

## Compiler fallbacks

Strict O3 (`-O3 --no-fallback`) compiled all 469 programs and the seven library
crates at the first try. **In five of the programs, seven functions still come
from the baseline generator**, which that option allows:

| Program | Functions left to the baseline generator |
|---|---|
| `library/formatting/arguments/forwarding` | `forward::call-0` |
| `language/plain_drops/bounds` | `spend_opened` |
| `language/plain_drops/projected` | `boxed_again`, `of_hidden` |
| `dialect/dyn_bindings` | `upcast::call-0` |
| `dialect/raw_writes` | `redirects_it_through_a_dyn`, and a closure in `redirects_it_in_a_future` |

The compiler gives one reason for all: "shared code doesn't cover this use of a
generic type or of a witness".

The compiler's notes name more, 25 functions in the programs and 458 in `core`,
mostly generic SIMD operations and constants. But only those seven are in a
finished program, since O3 makes a copy for each type that a program uses.
`levels.py` therefore looks for each noted function in the linked program, and
at how its machine code starts.

| In all 469 programs | baseline | O3 |
|---|---:|---:|
| Functions of the programs themselves | 4,727 | 1,489 |
| Functions of the library, with the runtime's | 348,274 | 120,444 |
| Of both, from the baseline generator | 288,179 | 7 |
| Of both, routines that the linker adds at every level | 64,822 | 64,764 |
| Thunks, where a call through a pointer enters | 86,773 | 14,945 |

Thunks aren't counted as fallbacks, since only the baseline generator can write
them. Four of the linker's routines, such as `rattle_copy`, come from that
generator's sources too. The row about the linker's routines was counted once by
hand and isn't in the results. O3's own wrappers of shared code, 1,503 in all,
start like the baseline's functions. `levels.py` tells them by how they end.

## Files

| File | What it holds |
|---|---|
| `results/raw-LEVEL.json` | For each program, every different result of the five runs: ending, and size and SHA-256 of stdout and stderr. The bytes are there if they aren't the frozen ones. |
| `results/build-LEVEL.json` | The digests of the compiler, the sources and each program, the compiler's notes, and the counts of functions |
| `results/summary.json` | What `compare` finds in those: raw and normalized separately, the conversion, and the fallbacks |

`levels.py record o3 FILE` writes a level in full, as
`arm64-evidence/common/corpus.py compare` reads it.

## Run it

On Apple Silicon with macOS 26 or newer, Python 3.11 or later, rustc and the
Xcode command line tools, with a trusted native [hosted
compiler](../hosted/ARCHIVE.md) that matches the sources of the checkout:

```sh
python3 -B macos/levels/test_levels.py
python3 -B macos/levels/levels.py build COMPILER OUT --jobs 3
python3 -B macos/levels/levels.py run OUT
python3 -B macos/levels/levels.py collect OUT macos/levels/results
python3 -B macos/levels/levels.py compare
```

On a busy Mac `build` took 21 minutes and `run` 9. Both go on where they stopped,
and stop themselves if less than 25 GB of disk are free. `--only` takes some of
the programs, and `--levels baseline,quick,o3` adds the compiler's default level.

No crash reports are left behind, though a round of the set has 94 programs that
end by a signal. `run` answers the message that macOS sends when a process dies,
so the programs run without a debugger and still end by their signal.

## Limits

* One Mac, one version of macOS, and a finite set of programs. No theorem covers
  a Mac program here.
* The record is of main at 0791e341d (27 December 2026), and later changes of the
  compiler or the Mac runtime aren't in it. The compiler was built from the
  `rattle/` tree 77c423930871, which has the same code generators as that commit.
  The Mac writer and the runtime are those of the commit.
* The default level, Quick, was not run.
* No program here gets any standard input, or needs another crate than `std`.
* `test_levels.py` needs `arm64-evidence` and the test programs, which the Mac
  jobs on GitHub don't check out, so they don't run it.
