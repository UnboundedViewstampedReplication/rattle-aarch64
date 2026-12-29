# OW19. Reproducing the ARM64 cat image

## The whole command, from source

After the [Linux bootstrap](../../../ARM64.md#build-the-compiler-and-run-hello),
with Bazel, run the [proof command](../theory/program.py) with a fresh
output directory outside the checkout.

```sh
python3 -B arm64-evidence/ow/theory/program.py cat /tmp/small-cat --kernel proved
```

It passed for `ended` (new kernel, 15 minutes, 9.2 GB) and for cat (proved
kernel, 42 minutes, 11.6 GB), on a 31 GB container with `JOBS=4` and a warm
Bazel cache. The figures are the sum of resident memory and the wall time.
The output of `ended` took 11 GB of disk. [Recorded output](whole.txt):
both verdicts and terms report no axioms, the words are the file's and the
three changed terms are refused.

| Program | Today's SHA-256 | Earlier record |
| --- | --- | --- |
| cat | `fa8e58cd37467f4af19b7ae7cd39fc3c9ab9ea16abeb56c7726b61c70ed9a021` | [`81762d7a…`](../../cat-both.txt) |
| ended | `162c5a0ffb4b4c9911d36fb3eca2b75eccef1e924a8b7debcdf026743dee0931` | [`f7e3272b…`](../../ended.txt) |

Cat's linked MIR is byte for byte the committed `CatBytes.antt` and its
image has the same size, so the difference comes from the code generator
or linker sources, which changed since the earlier record. Which change
it is wasn't isolated.

With `MEMORY=64MiB` the command stops in `antt-core` with `ResourceLimit`,
says so and publishes no file. `MEMORY=1GiB` is enough for `ended`: the
limit is per task.

## The earlier replay from linked MIR

Starting from the 85,675 linked MIR bytes in the committed
`CatBytes.antt`, the small generator rebuilt the 135,168 byte ARM64 Linux
executable. The file matched the archived executable byte for byte with
`cmp`. Its SHA-256 also matches both the executable and the theorem's words
in the [archived two-kernel audit](../../cat-both.txt). Running the new
image under LinuxKit with 4 KiB pages reproduced every byte of a 65,793
byte input containing every byte value and a final partial block.

## What this run establishes

* The staged Rattle compiler built interfaces for the seven library crates
  and cat, then emitted 2,253 bytes of raw cat crate MIR from
  `rattle/tests/programs/cat/src/main.rt`. The output is `crate.mir`.
* Separately, `mirbytes.py --check` verified the serialization of the
  committed linked MIR, saved as `linked.mir`. The generator reads
  `CatWhole`, which uses the committed bytes. In a private tree with a fresh
  AnTT cache, [view.sh](../theory/view.sh) prepared the architecture overlay.
  [compute.sh](../../../rattle/bootstrap/aarch64/mini/compute.sh) then ran
  from the completed mount stage through survey, layout and assembly.
  The replay skips its duplicate overlay preparation.
* This replay's link between these inputs depends on the earlier verdict.
  It did not regenerate `verdict --mir`, prove that the linked MIR
  follows from today's source, or recheck `F0.final`, `Program.theorem`
  or the negative controls. AnTT normalization uses cached items and
  native extensions. For the full workflow see [program.py](../theory/program.py).

## Replay

From the repository root on AArch64 Linux with Bash, Python 3, GNU tools,
Linux Rattle and AnTT, supply the absolute paths of the executables and
a fresh output directory. The script reads only the supplied source archive
and requires the recorded ELF digest. The archive excludes the frozen image.

```bash
set -o pipefail
export ANTT=/usr/local/bin/antt RATTLE=/usr/local/bin/rattle
git archive HEAD rattle antt/lib antt/port antt/third_party x86-model arm64-evidence/ow/theory |
  bash arm64-evidence/ow/program/replay.sh /tmp/result
```

[Recorded output](result.txt) includes the revision used for the input
archive, binary digests, source digests and build summary. To compare a
local copy of the archived program directly, run
`cmp /tmp/result/cat /path/to/archived/cat`.
