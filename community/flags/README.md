# Which ARM64 targets accept CFINV and RMIF?

Both need FlagM. If Linux support includes Cortex-A76 or Neoverse N1,
keep a path that uses neither instruction. Clang accepts LSE atomics on
both targets, but rejects CFINV and RMIF. Neoverse V1 shows why AXFLAG
needs a separate check.

This tests the processor question in
[punnerud/rattle-mpe#12](https://github.com/punnerud/rattle-mpe/issues/12)
with five instructions in isolation.

## Try another processor offline

From the repository root, use Python 3.7 or later and Clang with its
AArch64 assembler. No ARM machine, Linux SDK or Rattle build is needed.

```sh
python3 -B community/flags/check.py cortex-a72 cortex-a76 neoverse-n1 neoverse-v1
```

Apple Clang 21 and Homebrew Clang 23.1.7 gave the same result.

```text
target adds cas cfinv rmif axflag
-march=armv8-a yes no no no no
-march=armv8-a+flagm yes no yes yes no
-march=armv8.5-a yes yes yes yes yes
-mcpu=cortex-a72 yes no no no no
-mcpu=cortex-a76 yes yes no no no
-mcpu=neoverse-n1 yes yes no no no
-mcpu=neoverse-v1 yes yes yes yes no
```

[check.py](check.py) assembles each instruction separately and discards
the output. It checks the three architecture rows and reports the CPU
rows you request. A `no` means Clang named the missing feature. Other
errors stop the check. These rows describe Clang's targets only.

## Check the machine running Linux

### Raspberry Pi 4 Model B without a compiler

On the physical board with 64 bit Linux and userspace, review
[pi4.sh](pi4.sh) and run `sh community/flags/pi4.sh` from the repository root.
The script reads the model, page size and CPU features Linux reports.
It stops if it cannot identify the board or Linux reports LSE.

[Post the three lines in issue 84](https://github.com/parasxos/rattle-arm64/issues/84)
and confirm you used a physical board. The script sends nothing. It cannot
distinguish a real board from a guest that presents the same model.
This only checks the hardware requirements for the joint experiment.

### Optional check for Open Rattle’s hardware recorder

The two memory ordering tests below need no fixed addresses. Open Rattle’s separate [instruction recorder](https://github.com/openrattleorg/rattle/discussions/9029#discussioncomment-20960147)
maps memory at addresses that need at least 46 bits. To see the kernel’s
configured width, run

```sh
sh community/flags/va.sh
```

The [script](va.sh) reads a local kernel configuration file if available.
A result of `unknown` says nothing about the board. A wide enough range
alone does not guarantee that the mappings will succeed.

### Other Linux boards

On AArch64 Linux with recent kernel headers, [linux.c](linux.c) reads
the [kernel's hardware capabilities](https://docs.kernel.org/arch/arm64/elf_hwcaps.html).
It runs at the Armv8-A baseline.

```sh
out=$(mktemp -d)
cc -march=armv8-a community/flags/linux.c -o "$out/flags" && "$out/flags"
```

A 1 means Linux advertises the feature to this process. In a VM, run
the check inside the guest.

On a Pi 4 or Pi 5 with 64 bit Linux, this prints the model, page size and
feature line. It sends nothing. For other machines, supply a label such as
`sh community/flags/collect.sh "Graviton2"`.

```sh
sh community/flags/collect.sh
```

[Share those three lines](https://github.com/parasxos/rattle-arm64/issues/84).
In our M2 Max Linux guest we got `4096` and `LSE=1 FlagM=1 FlagM2=1`.
Our [Linux bootstrap](../../rattle/compiler/backend/aarch64/BUILDING.md)
requires LSE, which a Pi 4 lacks. The feature and ordering checks need no Rattle installation.

We [ran Hello World](https://github.com/punnerud/rattle-mpe/issues/12#issuecomment-8226369157)
in that guest with Morten’s first experimental build. It could silently
change a constant in other programs. For any new trial use his
[replacement build](https://github.com/punnerud/rattle-mpe/releases/tag/linux-arm64-2026-12-30-2).
It does not check proofs. Running Hello World tells us nothing about thread ordering.

| Instruction | Feature | Linux flag |
| --- | --- | --- |
| CAS | LSE | `getauxval(AT_HWCAP) & HWCAP_ATOMICS` |
| CFINV, RMIF | FlagM | `getauxval(AT_HWCAP) & HWCAP_FLAGM` |
| AXFLAG | FlagM2 | `getauxval(AT_HWCAP2) & HWCAP2_FLAGM2` |

If a required bit is missing, choose baseline code or stop at startup
before reaching that instruction. Keep the check itself on the baseline.

## Take the source to an offline board

Download [the source archive](https://parasxos.github.io/rattle-arm64/pi4.tar.gz)
and [checksum](https://parasxos.github.io/rattle-arm64/pi4.tar.gz.sha256).
On the board, save both files in an empty directory, then run

```sh
sha256sum -c pi4.tar.gz.sha256 && tar -xzf pi4.tar.gz
```

This gives you the scripts above, the sources needed for the two tests below
and their license notices. To make your own copy from a trusted checkout,
run `python3 -B community/flags/pack.py pi4.tar.gz > pi4.tar.gz.sha256`
in the repository root with fresh output filenames.

## Can both threads read zero?

Start two locations at zero. Each thread writes 1 to its own location,
then reads the other one. With plain stores and loads both can read zero.
The ordered pair here forbids that outcome on ARM64.

On AArch64 Linux with Python 3.7 or newer and GCC supporting
`-mno-outline-atomics`, run this from a checkout:

```sh
python3 -B community/flags/pair.py
```

[pair.py](pair.py) generates just those two variants from our
[store buffering tests](../../rattle/compiler/backend/aarch64/model/tests/litmus).
It leaves out the separate atomicity tests that require LSE. It builds
temporary assembly and a C harness for Armv8-A. It does not build a compiler.

One run on 31 December 2026 in an ARM64 Linux guest on an Apple M2 Max,
using GCC 13 and the harness at `72e96ddac`:

```text
seed=1 layouts=3 runs_per_variant=300000
sb.stlr+ldar both_zero=0/300000
sb.str+ldr both_zero=2227/300000
```

The counts will vary. Zero in the plain control makes the run inconclusive.
A nonzero count in the ordered test needs investigation. A finite sample
cannot prove a property of the processor. This is our half of a proposed
[joint run](https://github.com/punnerud/rattle-mpe/issues/12#issuecomment-8237088800)
on the same physical board.


## Comparing results with rattle-mpe

On a Pi 4 without LSE, keep the two projects’ results separate. The
[rattle-mpe wrapper](https://github.com/punnerud/rattle-mpe/blob/124fe1f0d1b252cead6dae6f158ed1eb4ba85ac3/rattle/tools/linux-arm64-trial/ordering/check.py#L38-L46)
at this revision runs `lse` first and counts its failure. A comparison on
this board needs the `loops` tests with their plain controls and an explicit
skip for `lse`. Report any `weak-loops` results separately. The source
archive contains only our half of the proposed experiment.
