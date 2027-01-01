# Upstream's proved programs on a Mac

[check.py](check.py) takes the programs of the [common comparison
set](../../arm64-evidence/common/README.md) that upstream proves, and puts each
through the installed `--prove` driver on Apple Silicon. It records three outcomes
for each: what the proof said, whether the accepted MIR became a Mac program, and
whether that program did what it does on x86-64 Linux.

| Stage | Outcome of 384 programs |
|---|---|
| Proof | **384 accepted** |
| Code generation | **379 built**, 5 refused |
| Execution | **374 the same as on Linux**, 5 differ, 5 not reached |

This is one run on an M2 Max with macOS 27.3 and the published 0.3.2 tools.
[results.json](results.json) has a line for each program. The same means the same
exit status or signal and the same bytes of stdout and stderr.

**Only the first row is a theorem.** It is about each program's MIR in the ARM64
Linux model. The other two are tests: no proof covers the code generator, the Mac
runtime, the linker or a Mac executable.

## Which programs

The set has 469 programs. Upstream's BUILD files declare 384 of them proved and the
other 85 `proved = False`, and `results.json` names those. Nothing else was left out.
14 of the 384 bring their own specifications or proofs, and the rest use the driver's
default tactic. Only 7 have an `ensures`, so for most the proof says that they are
safe, and not that their results are right. 40 panic on purpose, which a proof
allows unless the program promises not to.

## The ten that didn't pass all three stages

| Program | Stage | What happened | Why |
|---|---|---|---|
| `first_programs/sequences`, `library/integers/dense_matches`, `library/iterators/impls`, `library/simd/sum_overflows`, `library/threads/handles` | code | `no room for the stubs after the code` | A [limit of the published emitter](../hosted/MIXED.md#limits). The sources have a fix since `7bfcee0e0`, which isn't in 0.3.2. |
| `library/paths/attributes` | run | Exit 125 | The Mac runtime doesn't answer `fchownat` (Linux call 54). |
| `library/paths/tree` | run | Exit 1, error 84 | It makes a file whose name is the byte `ff`, which APFS refuses. |
| `library/net/options` | run | `false` where a multicast send should pass | macOS wants the outgoing interface set first. |
| `library/io/extensions` | run | 770, not 259 | The device number of `/dev/null` differs between the systems. |
| `library/pointers/heap/rebuild` | run | `false`, not `true` | It asks whether blocks of the heap lie next to each other. |

All five also differ in [unproved builds of the whole set](../levels/README.md#what-differs-from-linux). A small program for each, with when to expect it, is in [mismatches](../mismatches/README.md).
They say something about macOS or its runtime, and nothing about the proofs.

Four programs ask for a limit on their address space, which macOS refuses. They ran
without it: `library/io/many_readers`, and `reclaimed`, `refused` and `unclaimed` of
`library/pointers/heap`.

## What is kept

* **The checked MIR.** The driver returns the bytes that the verdict accepted. The
  runner writes them to `WORK/mir`, gives the emitter nothing else, and records
  their SHA-256 in `results.json`. [mir.tar.xz](mir.tar.xz) has all 384 files of the
  recorded run, 101 MB unpacked.
* **What each proof assumes.** The compiler lists the axioms that a verdict uses,
  and notes changed limits. All 384 have an empty list and no note.
* **What all of them rest on.** The digests of the compiler, the checker, the driver,
  the 42 logic libraries and every checked file of the standard library, and the
  [modules that upstream leaves out](../package/dev/host/README.md#what-the-proof-checks)
  of its library proofs. A program that needs one of those gets no verdict.

`check.py replay` builds the kept MIR again with the emitter alone and compares the
assembly with the recorded digest. All 379 built programs gave the same assembly.

## How it is checked

* **The driver decides every step.** The runner calls the installed `verify`,
  unchanged, for every program. It skips a step only if the same command has already
  run for the library, whose proof takes 26 minutes. Each program still has its own
  theorem and its own verdict.
* **The stages can fail one at a time.** `check.py control` uses the real tools on
  one [small program](../package/dev/host/counterexample/larger.rt). With its two
  results swapped, the proof is refused. With the last byte of the accepted MIR cut
  off, the emitter refuses. With another number expected, only the run differs.
* **A crash isn't a refusal.** A step that is killed or takes over an hour is
  recorded as `failed`. There was none.
* **Repeats agree.** 12 programs were proved and built twice from the same library
  proof, with the same MIR, assembly and program. `macos/hello.rt` was proved in a
  separate run for 0.3.0, and [its MIR](../package/dev/host/verified.json) is the
  same too.
* [test_proved.py](test_proved.py) tests the runner with stand-ins for the compiler,
  the emitter and the linker, checks that a changed record is noticed, and compares
  the archive with the record. It needs no Rattle compiler.

## Run it

On Apple Silicon with Python 3.11 or later, the Xcode command line tools and an
installation of Rattle 0.3.2 or newer:

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
python3 -B macos/proved/test_proved.py
python3 -B macos/proved/check.py run "$kit" "$HOME/proved" --jobs 3
python3 -B macos/proved/check.py control "$kit" "$HOME/proved"
python3 -B macos/proved/check.py replay "$kit" "$HOME/proved"
python3 -B macos/proved/check.py judge "$HOME/proved/results.json"
```

A run that stops goes on where it was. The library's proof took 5.6 GiB of memory
and leaves 2.8 GB on disk. A program takes about 27 seconds and 1.3 GiB, measured on
a Mac that was busy with other work.

## Limits

* The installation was unpacked by hand from the archives that the public formula
  pins, and not by `brew install`.
* Each program ran once, as upstream's test runs it. `library/net/empty` passed
  here, and [fails in some runs on a Mac](https://github.com/parasxos/rattle-arm64/pull/44).
* These are upstream's test programs, written to be provable. The count says how
  much of upstream's set works here, not how often a new program is proved.
* [Another port](https://github.com/jiayaoqijia/rattle-arm/blob/64bb50c00ceca6502d41ca507da4cbbecb8ea1fe/README.md)
  reports 699 proved programs on a Mac. It counts other test folders too, so the two
  totals don't compare.
