# The compiler's proof steps, replayed on a Mac

30 December 2026. **All 235 rows of [table.tsv](table.tsv) pass, none fails and none is blocked:** the 230 crates that
upstream's compiler and CLI are made of at `5543430c9`, the code generator and the standard library among them, and
the 5 checked logics they are proved in. The steps that Bazel runs on Linux (`logic`, `interface`, `contracts`,
`theorem`, `typing`) ran again on macOS, one crate at a time, with the compiler of the released kit 0.4.0.

| | |
|---|---|
| machine | Apple M2 Max, 12 cores, 64 GB, macOS 27.3 (26C62) |
| compiler | `bin/rattle-host` of kit 0.4.0, sha256 `492d8228f967c7525dec40dffd8af679f983e72b2862b38fa0c4ec3e2331b97b` |
| time | 211 minutes of steps, one after another, on a Mac that ran other work |
| longest crate | 971 s, `passes/simplify` |
| largest crate | 12.39 GB of memory, `proving/proof-terms` |
| written | 49.9 GB of step outputs |

## What it shows

Each proof step of each of those crates is accepted by the Mac build of the compiler, starting from a store that
had no proof output. What a crate reads of the crates below it was made by this run, on this Mac.

## What it doesn't show

- **Nothing about the code a compiled program runs.** No object code, linker or Mac binary is covered.
- **Not macOS as a target.** The steps are for `aarch64-linux`, the only arm64 target that the compiler has, the one
  its Mac builds compile their crates for too. The run shows that a Mac can check these proofs.
- **No second checker.** The compiler that proved them on Linux, built for the Mac, checked them again.
- **Not a Mac without Linux.** Bazel on Linux made the list of steps, the generated sources and two generated logic
  trees (the call table and the x86 model). The Mac read them.
- **One crate isn't the commit's text.** `cli/source-hash` holds a hash of the compiler's sources, and the one used
  here is that of a later tree. The other generated files were copied from a Linux workspace that had proved later
  trees of this port, which change none of what they are generated from.

## The run

- Up to row 204 every output was kept. The table's last column is the disk that a row's files took when it was
  written, so it is larger for those rows.
- It waited from 13:50 to 14:01 while the Mac was on battery.
- At 15:00 it stopped in `compiler/resolve`, under its floor of 17 GB of free disk. The finished `.theorem`,
  `.typing` and step cache files, which no later step reads, were deleted by hand. It went on, dropping each crate's
  files once all that read them had passed, and `resolve` ran again from its start.
- [replay.py](replay.py) is the runner that wrote the table. Afterwards its arguments and its table's heading were
  tidied, and the one way for `plant.sh` to hand a step its line was added. The heading of [table.tsv](table.tsv)
  was rewritten in the same words. No row was changed.

## A false statement is refused

[plant.sh](plant.sh) gives `proving/logic-hashes` a function that returns 1 and runs it through the same runner, twice.
With the contract `ensures { result ≡ 1 }` the crate passes. With `ensures { result ≡ 2 }` its theorem step is
refused: ``⟦result ≡ 2⟧ where result = 1 … the goal does not follow``. The crate has no `proofs/`, so the script
gives the step one line that names the tactic which tries the goals.

## To repeat it

On arm64 Linux, in `rattle/` of a checkout of the commit, with Bazel as for [a full proof run](../proof-run/README.md):

    ../arm64-evidence/mac-proof-replay/export.sh /tmp/work

It runs the proofs once (about 73 minutes) and writes `/tmp/work.tar`. On an Apple Silicon Mac with kit 0.4.0
installed, from this folder:

    mkdir /tmp/work && tar -xf work.tar -C /tmp/work
    python3 -B replay.py /tmp/work /tmp/store "$(brew --prefix rattle-arm64)/libexec"

The table is `/tmp/store/table.tsv`. A stopped run goes on when started again. It drops files as it goes and needs
about 6 GB free beyond the 17 GB that it leaves alone. With `RO16_KEEP=1` it keeps everything and needs about 55 GB.

`export.sh` puts together, as one script, the commands by which the files of this run were read. It hasn't been run
as a whole. A run of `replay.py` that drops from the first crate to the last hasn't been made either: the 6 GB is
computed from the sizes of the outputs.
