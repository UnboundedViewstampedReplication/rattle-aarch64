# Christopher Owen’s slots test on Apple M2 Max

[Christopher Owen](https://github.com/parasxos/rattle-arm64/issues/33#issuecomment-8163726880)
wrote [a program](https://github.com/christopherowen/rattle-arm64/blob/ec9fd4e370dd5d1938884a2f4e78bed4cb5280be/rattle/ports/arm64/tests/programs/Slots.antt)
that puts a store at the edge of a signed offset, then moves it down eight bytes.
We built his revision and ran its ARM64 Linux executable directly in a Linux
guest on an Apple M2 Max. It exited with status 0. No function was left out.

| Output words (one based) | Values checked | Result |
| --- | --- | --- |
| 1 to 48 | Local 23 at x29 − 256, plus 47 guards | 48/48 |
| 49 to 96 | Local 24 at x29 − 264, plus 47 guards | 48/48 |
| 97 and 98 | Two parameters at x29 − 256 and −264 | 2/2 |
| 99 and 100 | Two locals at sp + 16384 and +16376 | 2/2 |
| 101 and 102 | Two locals at x29 − 2040 and −2048 | 2/2 |

## Check the recording

From this repository’s root, use Python 3 to read the [816 bytes](words.bin)
as 102 little endian words. No compiler or ARM machine is needed.

```sh
python3 community/stack/owen/check.py community/stack/owen/words.bin
```

[Run log and hashes](record.txt) · [AnTT build report](compiled.txt) · [Explore two store encodings](https://parasxos.github.io/rattle-arm64/slots.html)

This checks the final values printed by the program. It cannot say which
instructions wrote them or what changed between writes. For those questions
see [Owen’s QEMU trace](https://github.com/christopherowen/rattle-arm64/blob/ec9fd4e370dd5d1938884a2f4e78bed4cb5280be/rattle/ports/arm64/tests/trace_slots.py).
We did not run the tracer. Our guest had 4 KiB pages.
[His theorems](https://github.com/christopherowen/rattle-arm64/blob/ec9fd4e370dd5d1938884a2f4e78bed4cb5280be/rattle/ports/arm64/README.md#L21)
assume 64 KiB pages. The build reused 394 of 903 imported modules from
the cache during the Compiled check. This result is an execution test.

## Where the second parameter went

On an M2 Max running macOS 27.3 we ran six instructions from
[Owen’s report](https://github.com/parasxos/rattle-arm64/issues/33#issuecomment-8163726880).
The second parameter first landed at `x29-40`. We read it back from
`sp+232`, the same address, before copying it to `x29-264`.

| Instruction word | Change in the parameter frame |
| --- | --- |
| `f81003a1` | `x29-256` took `0123456789abcdef` |
| `f81d83a2` | `x29-40` took `fedcba9876543210` |
| `f94077e3` | No change. The load returned `fedcba9876543210` in x3 |
| `f90007e3` | `x29-264` took `fedcba9876543210`. The copy at `x29-40` stayed there |

All 34 words matched after each step. In two separate runs, `f9006be0`
and `f90067e0` each changed one local and left the other 57 words intact.
The 48 locals in each run and the two parameters match words 1 to 98
of the Linux recording.

On little endian ARM64 with Python 3 and `cc`, run

```sh
python3 -B community/stack/owen/probe.py
```

[The probe](probe.S) reconstructs the frame sizes from Owen’s offsets.
For the locals, 256 + 208 gives 464 bytes. For the parameters, 264 + 8
gives 272 bytes. [The checker](probe.py) reads the six instruction words
from the linked library and compares snapshots of the bytes from sp up
to x29, excluding x29. This tests those instructions in isolation.
Only Owen’s tracer follows the full program one instruction at a time.

## Run the program

In a fresh ARM64 Linux workspace with Git, Bash, GNU tools, Python 3,
patch, rsync and an absolute path to the Linux AnTT executable in `ANTT`,
run the following after reviewing the pinned sources.

```sh
set -eu
: "${ANTT:?Set ANTT to your Linux AnTT executable}"
export ANTT JOBS=2
work=$(mktemp -d)
git clone https://github.com/christopherowen/rattle-arm64.git "$work/owen"
cd "$work/owen"
git checkout --detach ec9fd4e370dd5d1938884a2f4e78bed4cb5280be
cd rattle
bash bootstrap/mounts/generate.sh
cd ports/arm64
bash merge.sh ../.. "$work/tree"
mkdir "$work/programs"
bash tests/run_programs.sh "$work/tree" "$work/programs" slots
sha256sum "$work/programs/slots/words"
```

The expected output digest is
`b0a236bad84f1885914c0e50e70f207a64e9ee44e38ddd83f54cafb7ab76114a`.
Our run used a source archive of the pinned commit inside a container
without network access. The image lacked rsync, so we used `cp -a`
for the final copy into a new empty directory. The test and source files
were unchanged.
