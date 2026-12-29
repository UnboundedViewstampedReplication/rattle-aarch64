# Linux calls against native output

A program for x86-64 keeps x86-64's numbers of flags and layouts of structures, and on AArch64 the
runtime translates them. `calls.rt` makes such calls in Rattle, `calls.c` makes the same ones through
AArch64's own glibc, and both print what they got by name. On an AArch64 Linux machine:

```sh
python3 -B linux-arm64/calls/check.py --rattle PATH   # --library PATH if built/ isn't beside it
```

It covers the four flags of `open` whose bits differ (through `open`, `openat`, `openat2`, `pipe2`
and `fcntl`), `struct stat`, `struct epoll_event`, `struct semid64_ds`, the records of `getdents`,
the calls that AArch64 lacks (`open`, `pipe`, `dup2`, `poll`, `select`, `rename` and the rest), and
their error numbers. The controls run the program once with one of x86-64's numbers replaced by
AArch64's and once with one structure offset moved, and the comparison has to refuse both.

Measured on kernel 7.0.14 with 4 KiB pages, glibc 2.39 and GCC 13.3, in a virtual machine on a Mac,
with a compiler of 26 December 2026: 172 of 173 lines equal. The one difference is an `open_how`
over 256 bytes, which the runtime refuses (`E2BIG`) and Linux takes.

The present program, which masks a byte that it narrows, gave the same 172 of 173 on GitHub's ARM Linux
machine (kernel 7.0, glibc 2.39), and both controls were refused
([run 52349776217](https://github.com/parasxos/rattle-arm64/actions/runs/52349776217)).

Limits: the reference is AArch64's Linux, not an x86-64 machine, so it says that a call means the
same, not that x86-64 would answer the same. The x86-64 numbers and offsets in `calls.rt` are written
by hand. `getdents` is compared with `getdents64`. Calls that need privileges, a terminal or a second
machine are not made, and the build is `--unproved`.
