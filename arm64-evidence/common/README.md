# A common comparison set

469 of upstream's own test programs, frozen with what each one does on
x86-64 Linux. Any port can run them and compare, whatever its own names for
them are. They come from [anthropics/rattle](https://github.com/anthropics/rattle)
at commit `3237c1496bb7`.

[manifest.json](manifest.json) has one line for each program:

| Field | What it holds |
| --- | --- |
| `id`, `label` | Its path below `rattle/tests`, and Qubitpage's name for it |
| `tests` | Upstream's Bazel tests of it |
| `sources`, `upstream` | SHA-256 of every source and of the output fixture, and the exit status that upstream declares |
| `protocols` | Arguments and `ulimit` options, for the two ways to run it below |
| `expect` | For each of the two: exit status or signal, and size, SHA-256 and file of the raw stdout and stderr |

Standard input is empty for all, since none of upstream's tests of these
programs gives one. An output that isn't one of upstream's fixtures is in
[expected](expected). `left_out` names the 42 other files with a `main`,
each with its reason.

## Two ways to run a program

- **`declared`** is what upstream's `program_test` does: it passes a scratch
  folder, or the arguments that the test names, and sets the stack limit.
- **`bare`** passes no argument, as Qubitpage's scripts do.

The difference matters for 11 programs. Ten of them, in `library/paths` and
`library/io`, take the folder from their first argument. Without it they panic
before they test anything, on Linux too, so a port that panics as well counts
as the same. `library/io/shared` prints something else. A total is only
comparable with another of the same kind.

## Compare a port

Build the programs, one executable for each `label`, then:

```sh
python3 -B corpus.py check ../../rattle
python3 -B corpus.py run PROGRAMS result.json --runs 5
python3 -B corpus.py compare result.json
```

`compare` lists every program that differs, and counts each way of running
separately, once raw and once normalized. Raw means the same ending and the
same bytes of stdout and stderr. Normalized differs in one thing: exit 101
counts as the signal of a panic, because Qubitpage's runtimes for macOS and
Windows end a panic so. It hides no difference in output. `run` needs Linux or
macOS. A limit that the system refuses is left out and reported.
On macOS every program that ends by a signal can leave a crash report, and one
round of the set has 94 of them.

A panic's message names the source file as the compiler was given it, with its
line. The frozen ones come from unchanged sources, built inside the folder of
the main file, so build them that way too.

## Where the results come from

Upstream publishes no compiler, so a
[workflow](../../.github/workflows/common-reference.yml) builds one from its
source on a GitHub runner with x86-64 Linux:

1. [reference.sh](reference.sh) has AnTT compile the compiler. That took
   4 h 22 min, and leaves 11 functions out, most of them about floats.
2. [rebuild.sh](rebuild.sh) has that compiler build itself, with none missing.
3. `corpus.py build` compiles the programs without a proof or optimizer, and
   `corpus.py run` runs each one five times each way.

The declared runs of all 469 gave the status and stdout that upstream declares,
and no program gave two different results. The compiler of step 1 builds 466 of
them, each the same byte for byte as the one from step 2.
[test_corpus.py](test_corpus.py) shows that `compare` refuses a changed byte, a
changed ending, a missing program and two runs that differ.

## Other totals

| Total | What it counts | In this set |
| --- | --- | --- |
| Upstream, 469 | Programs in five test folders that its BUILD files make from `std` alone | 468. `language/macros/variables` needs a variable at build time. The 469th here is `dialect/local_structs`, which names another crate and builds without it |
| Qubitpage, 466 | Files with a `main` in the same folders that build for Linux and Windows with their compiler, run `bare` | Not known by name, see below |
| Codex on the Mac, 63 | A sample from 27 December 2026, 19 of them run without the argument that upstream passes | 62, listed in [codex.tsv](codex.tsv). `library/floats/spilled` exists only in this port |

**Qubitpage** (`31a6c67d5a6d`) searches the same 511 files, which have the same
names there. It reports 466 programs and 41 files that `std` alone can't build,
and doesn't say which. That makes 507. Its script has a third count, for
programs that build for Linux but not for Windows, which the page leaves out.
So 466 there and 469 here aren't the same set until someone runs its
programs under these labels. Two more differences to expect:

- Its script adds a `#![targets(...)]` line to nearly every main file. From
  reading it, the line numbers in panic messages are then one higher.
- Its totals count exit 101 as the panic signal, so they compare with
  `normalized`, not with `raw`. For Windows it compares stdout and the status,
  and not stderr.

**Codex's** 63 were compared with upstream's fixtures and never with a run on
Linux. Its 59 of 63 can't be read as a share of this set.

## Limits

- The results are from one kind of Linux host, an ordinary user, and unproved
  builds without the optimizer.
- Upstream declares no stderr, so for stderr the run is the only authority.
- No program here is given any standard input, or needs another crate than
  `std`.
