# Where does BL leave the return address?

On ARM64 Linux or an Apple silicon Mac, save [probe.c](probe.c) in an empty directory.
Use a C compiler with GNU inline assembly. No Rattle installation is needed.

```sh
cc -O2 -Wall -Wextra probe.c -o probe && ./probe
```

On an Apple M2 Max we got the same two lines natively on macOS 27.3 with
Apple clang 21.0.0 and in an ARM64 Linux guest with GCC 13.3.

```text
PASS BL 0x94000003 target=PC+12 X30=PC+4 NZCV=16/16
PASS BL 0x94000004 target=PC+16 X30=PC+4 NZCV=16/16
```

William Arnold (Aphoh) [reported the same two lines on NVIDIA Grace (Neoverse V2)](https://github.com/openrattleorg/rattle/issues/7#issuecomment-8260455212).
The report leaves the operating system, compiler and virtualization unspecified.
The [Neoverse N2 run](https://github.com/parasxos/rattle-arm64/actions/runs/53124310807/job/164506411095)
matched [both lines](grace.stdout) on Linux. Our [ARM64 job](../../.github/workflows/github-hardware.yml)
repeats that comparison whenever the probe changes. To compare your run
locally, save both files in the same directory and run

```sh
./probe > probe.stdout && diff -u grace.stdout probe.stdout
```

PC here means the address of the call. Before each call we set the four flags to
each of their 16 possible combinations in turn. At the destination we read
the instruction address, X30 and the flags before returning. A mismatch
prints the first failing case for that word and makes the process exit 1.

The first word is the call at [step 23 on two Macs](../m4-max).
The second comes from the [Open Rattle case](https://github.com/openrattleorg/rattle/blob/f8e8aefc3269fa9646b4e10434ff945426de0973/arm64-model/test/hardware/crosscheck.txt#L511-L513)
that [ethaenall ran on Apple silicon](https://github.com/openrattleorg/rattle/issues/7#issuecomment-8114784281)
and [Aphoh ran in the AnTT model](https://github.com/openrattleorg/rattle/issues/7#issuecomment-8127351869).
This little test isolates the two instructions. It measures neither the full
programs nor the correctness of a compiler.

[Send the two lines and your CPU model](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml).
Please mention any VM or emulator.
