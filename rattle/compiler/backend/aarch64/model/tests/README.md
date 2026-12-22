# Tests of the model against hardware and Linux

Each needs AArch64 Linux.

- ABI data against the kernel's headers and the running kernel: `abi/check.sh` (needs `antt` or `ANTT`, gcc, python3).
- The lowering against the processor: `virtual/run.sh`, and `virtual/selftest.sh` for that check itself (`virtual/README.md`).
- Litmus tests of the memory order: `d=$(mktemp -d) && python3 -B litmus/shapes.py "$d" && gcc -O2 -pthread -march=armv8.1-a -I"$d" litmus/litmus.c "$d/threads.S" -o "$d/litmus" && "$d/litmus"`
