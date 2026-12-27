# Reordering on ARM64 hardware

An ARM64 processor may let other threads see the accesses of a thread in
another order than the program has them, unless the instructions forbid it.
Here two threads race on two words, millions of times, and the program counts
every outcome that no interleaving of the two explains. Such an outcome is
called a witness. Rattle's code for the ordered operations must never show
one. The same program with the order taken out of its instructions has to,
or else the test couldn't have noticed.

[arm64-evidence/atomics](../atomics/README.md) reads the order of the same
operations from the machine code.

## Results

Main's Quick and O3 of 2026-12-27 (`rattle-host` 7b65ce9e3e1d, the `rattle/`
tree 77c423930871) built two programs, each for macOS and for Linux. The
functions of the tests in order have the same machine code in both.

| System | Program | Tests in order × races of each | Witnesses |
| --- | --- | ---: | ---: |
| Apple M2 Max, macOS 27.3 | Quick | 33 × 12,800,000 | 0 |
| | O3 | 26 × 12,800,000 | 0 |
| Neoverse-V3, Linux 7.0.0, 4 cores hosted by GitHub | Quick | 33 × 12,800,000 | 0 |
| | O3 | 26 × 12,800,000 | 0 |
| The same M2 Max, Linux 7.0.14 in Docker Desktop | Quick | 33 × 6,400,000 | 0 |
| | O3 | 26 × 6,400,000 | 0 |

O3 has seven tests fewer because it leaves plain accesses without order, and
Quick doesn't.

This is how often the release and acquire tests showed a witness in 3,200,000
races, once both functions had lost their order:

| Shape | M2 Max, Quick | M2 Max, O3 | Neoverse-V3, Quick | Neoverse-V3, O3 |
| --- | ---: | ---: | ---: | ---: |
| `message` | 33,048 | 33,133 | 5,623 | 91,450 |
| `stores` | 8,371 | 109,329 | 5,775 | 273,221 |
| `observe` | 4,926 | 11,995 | 745 | 5,091 |
| `replace` | 83,702 | 433,920 | 31,029 | 648,984 |
| `buffer` | 265,614 | 527,688 | 53,212 | 740,559 |
| `loads` | 0 | 0 | 0 | 0 |
| `record` | 6,625 | 8,015 | 7,638 | 99,941 |

[mac.json](mac.json), [hosted.json](hosted.json) and
[container.json](container.json) have every test: its instructions, how often
each interleaving came up, the witnesses with the seed and round of the first,
the same for the weakened programs, and the machine. The rates depend on what
else a machine does, and the Mac was busy, so they don't compare processors.

**Where a 0 says nothing.** On the M2 Max and the Neoverse-V3, 15 of the 26
tests showed witnesses without their order. These 11 didn't, so the test can't
tell whether their order is needed there: `loads` in all four forms, `rmw` in
the other five shapes, and `stores` and `observe` with `sc`. In the last seven,
at least one thread uses `swp` or `ldadd` for both words.

**The container is no second Linux result.** There only `replace` and `buffer`
ever showed witnesses, also for plain `str` and `ldr`. A load passed an earlier
store, and nothing else moved, as on x86. Docker Desktop's Rosetta setting was
on, and Apple's processors have such a mode for it. That is the likely cause,
but it wasn't tested. A missing acquire or release can stay unseen in such a
container.

## The tests

`x` and `y` start at 0 and lie on cache lines of their own.

| Shape | First thread | Second thread | Witness |
| --- | --- | --- | --- |
| `message` | `x = 1; y = 1` | reads `y`, then `x` | it sees the new `y` and the old `x` |
| `stores` | `x = 1; y = 2` | `y = 1; x = 2` | both words end as 1 |
| `observe` | `x = 2; y = 1` | reads `y`, then `x = 1` | it sees the new `y`, and `x` ends as 2 |
| `replace` | `x = 1; y = 1` | `y = 2`, then reads `x` | it sees the old `x`, and `y` ends as 2 |
| `buffer` | `x = 1`, then reads `y` | `y = 1`, then reads `x` | both see 0 |
| `loads` | reads `x`, then `y = 1` | reads `y`, then `x = 1` | both see 1 |
| `record` | writes eight plain words, then the flag `y` | reads the flag, then the words | it sees the flag and an old word |

They are also known as MP, 2+2W, S, R, SB and LB. Each comes in these forms:

| Form | Accesses | Instructions in Quick and O3 |
| --- | --- | --- |
| `ra` | `store(Release)`, `load(Acquire)` | `stlr`, `ldar` |
| `sc` | `store(SeqCst)`, `load(SeqCst)` | `swpal`, `ldar` |
| `rmw` | `swap(AcqRel)`, `fetch_add(0, AcqRel)` | `swpal`, `ldaddal` |
| `fence` | plain, with `fence(SeqCst)` between | a `swpal` on the own stack between them |
| `plain` | plain | O3: `str`, `ldr`. Quick: `stlr`, `ldar` |

`record` has only `ra`, `sc` and `plain`, for its flag. The plain accesses
race, which the language leaves undefined, so a witness in `plain` is no
fault of the compiler. They show what the processor does with instructions
that have no order.

With `ra`, the language allows the witnesses of `stores`, `replace` and
`buffer`. Arm forbids them for `stlr` and `ldar`, and that is what is checked.

## How it runs

- [litmus.py](litmus.py) writes the program and enumerates the interleavings
  of each test. A witness is any other outcome, also a value that nobody
  wrote.
- A round has 128 pairs of words. Which thread has which word in its cache
  changes from round to round. In half of the rounds the threads wait for each
  other before each pair, and in the others they run freely.
- [order.py](order.py) runs each function in the emulator of
  `arm64-evidence/atomics`, checks what it does on its own, and works out from
  Arm's rules whether its accesses stay in order. This tells which tests must
  have no witness.
- It also makes the weakened programs. It takes the acquire and the release
  from every ordered access of one function, or of both (`ldar` becomes `ldr`,
  `swpal` becomes `swp`), and puts a `nop` in place of a fence. It then checks
  that the function still does the same on its own and is no longer in order.
- [run.py](run.py) races all of them in turn. The weakened programs are in a
  temporary folder, run a quarter of the rounds, and are deleted.

## Run it

On an Apple Silicon Mac, with a `rattle-host`:

```sh
python3 -B arm64-evidence/reordering/run.py OUT --host PREFIX/bin/rattle-host
```

On ARM64 Linux, with the programs that the Mac built, which are in `linux`:

```sh
python3 -B arm64-evidence/reordering/run.py OUT --programs arm64-evidence/reordering/linux
```

Both write `OUT/results.json`. The
[workflow](../../.github/workflows/reordering.yml) does the second on a hosted
machine, whose processor can differ from run to run. Two cores have to be free
most of the time, or few of the races are close.

## What it does not show

- Millions of races without a witness are no proof. They would have shown the
  mistakes that the weakened programs stand for, where those have witnesses on
  the same processor. Where they have none, the 0 says nothing.
- No processor here showed `loads` without order, though Arm allows it.
- Two threads and two words only. Nothing here tests whether two readers can
  disagree about the order of two writers.
- All words are `u32`. The atomics folder covers the other types.
- The baseline generator isn't covered. Its order comes from library functions
  that the test program shares, so they can't be weakened for one test alone.
