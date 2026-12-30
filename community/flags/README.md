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

On AArch64 Linux with recent kernel headers, [linux.c](linux.c) reads
the [kernel's hardware capabilities](https://docs.kernel.org/arch/arm64/elf_hwcaps.html).
It runs at the Armv8-A baseline.

```sh
out=$(mktemp -d)
cc -march=armv8-a community/flags/linux.c -o "$out/flags" && "$out/flags"
```

A 1 means Linux advertises the feature to this process. In a VM, run
the check inside the guest.

On a Pi 4, Pi 5 or Graviton2, [share your model, the output of
`getconf PAGESIZE` and the feature line](https://github.com/parasxos/rattle-arm64/issues/84).
For comparison, our M2 Max Linux guest reported `4096` and
`LSE=1 FlagM=1 FlagM2=1`. We also [built and ran Hello World](https://github.com/punnerud/rattle-mpe/issues/12#issuecomment-8226369157)
with [Punnerud’s experimental Linux release](https://github.com/punnerud/rattle-mpe/releases/tag/linux-arm64-2026-12-30)
in that guest. This optional step checks the compiler and a small program.
It does not test thread ordering. Our own [Linux bootstrap](../../rattle/compiler/backend/aarch64/BUILDING.md)
requires LSE, which a Pi 4 lacks.

| Instruction | Feature | Linux flag |
| --- | --- | --- |
| CAS | LSE | `getauxval(AT_HWCAP) & HWCAP_ATOMICS` |
| CFINV, RMIF | FlagM | `getauxval(AT_HWCAP) & HWCAP_FLAGM` |
| AXFLAG | FlagM2 | `getauxval(AT_HWCAP2) & HWCAP2_FLAGM2` |

If a required bit is missing, choose baseline code or stop at startup
before reaching that instruction. Keep the check itself on the baseline.
