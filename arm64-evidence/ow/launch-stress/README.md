# Launch stress on a Mac and on ARM64 Linux

[probe.rt](probe.rt) writes back its arguments, variables and standard input
byte for byte, then uses as many pages of stack as its first argument says.
[check.py](check.py) starts it with the eleven fixed shapes of
[the Linux entry probe](../cases/README.md#process-entry-ow20-and-ow26),
smaller where macOS takes less, and then with random ones from the same
generator and seed. It compares every byte and both counts, and expects one
argument too many of the last launch, which has to be reported.

```sh
# On an Apple Silicon Mac
rattle-mac probe.rt -o probe --unproved
python3 -B check.py ./probe
# On ARM64 Linux, with a probe that `rattle build --unproved` wrote
python3 -B check.py ./probe
```

Each passed 11 fixed and 15,000 random launches with seed 20261227, about
156 MB of arguments, variables and input, built without proofs:

* macOS 27.3 on an Apple M2 Max, 16 KiB pages, native program of the Mac
  compiler of revision `7114c55084af`. It took 14 minutes.
* Linux 7.0.14 with 4 KiB pages in a virtual machine on the same Mac, static
  program of the same compiler. It took 7 minutes.

One launch in sixteen goes deep, up to three quarters of the stack limit, and
the others use up to 64 pages. On Linux the limit is 8, 16, 32 or 64 MiB and a
local of `main` has to be in the mapping that the kernel names `[stack]`. The
Mac's runtime gives every program 64 MiB of its own whatever `ulimit -s` says,
so there the check is only that the depth fits. Neither run reads the initial
registers or the pointers on the initial stack. The entry probe does that on
Linux only.
