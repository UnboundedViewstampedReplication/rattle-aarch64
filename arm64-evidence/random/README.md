# Random programs on a Mac and on ARM64 Linux

[gen.py](gen.py) writes random programs and computes, in Python, what each has to print: wrapping and saturating
integer arithmetic of eight widths, shifts, rotates, odd divisors, bit counts, casts, branches, loops with
`break` and `continue`, an array in memory, and in every second program recursive functions.
[check.py](check.py) builds each program for the Mac and, from the same source, for ARM64 Linux, runs both
with the runner of [the common comparison set](../common/), and compares their output with Python's.

```sh
python3 -B arm64-evidence/random/check.py KIT --container NAME --out NEW_FOLDER
```

`KIT` is an installed Mac package's folder, and `NAME` a running ARM64 Linux container with `python3`.
Timeouts, crashes and differences are counted apart, for programs with and without recursion. A differing
program is kept by its seed and run once more. A program that a build refuses is listed and compared on
neither side. Control: a wrong expected value has to be reported on both hosts.

Result on macOS 27.3 (M2 Max) and Linux 7.0.14 ARM64, seeds 1 to 24, 40 functions on 4 inputs each: 23
programs accepted, and all 46 runs agreed with Python (12 programs with recursion and 11 without, on each
host). No timeout and no crash. 1 program (seed 16) was refused by the Mac package's build with
`no room for the stubs after the code`, a known limit of that package's code writer.

Limits: it is a test of these programs, not a proof. Both builds use the development generator, and both
compilers are the Mac package's: the Linux programs are built on the Mac and run in a container on it. No
floating point, structs, generics, heap or threads. The recursion is bounded, at most 1,023 calls deep.
