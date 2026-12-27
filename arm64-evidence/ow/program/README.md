# OW19. Reproducing the ARM64 cat image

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
* The link between these inputs still depends on the earlier verdict.
  This run did not regenerate `verdict --mir`, prove that the linked MIR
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
