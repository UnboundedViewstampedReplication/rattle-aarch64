# A checked first example

**The verdict here is about the program's MIR under the ARM64 Linux model. Nothing is claimed for the Mac
executable:** the code generator, the runtime that answers Linux calls on a Mac and the linker are not proved.

[src/main.rt](src/main.rt) clamps a value between two bounds. Its contract says that the result
lies between them and is the value itself if that does. [io/src/main.rt](io/src/main.rt) writes a file, reads
it back on a second thread and promises that the count it prints is at most 100. The automatic tactic proves
both, against the standard library that the hosted compiler proves on the Mac.

```sh
python3 -B macos/clamp/check.py PREFIX [--cache DIR]
```

`PREFIX` is an installed kit with the hosted compiler. For each program the check proves it, builds it with and
without the proof, runs both builds and requires the same output, and names the verdict's MIR from the build
record. Copies that promise too much, and a clamp whose body returns the value where it should return the bound,
are refused without leaving a program. A first run proves the whole standard library, which takes long and
several GB. A test of two programs, on macOS 27.3, Apple M2 Max.

On ARM64 Linux, [linux-arm64/clamp/check.py](../../linux-arm64/clamp/check.py) does the same with
the Linux compiler, whose verdict writes the executable:

```sh
python3 -B linux-arm64/clamp/check.py --rattle COMPILER --share SHARE [--cache DIR]
```

`SHARE` holds `logic/` and `library/`. [share.py](../../linux-arm64/clamp/share.py) `SOURCE GENERATED SHARE`
makes it from a tree of the compiler's revision and that compiler's generated files, and refuses a logic
library whose hash differs from theirs. The job `clamp` of
[the workflow](../../.github/workflows/linux-arm64.yml) does both on an ARM64 Linux machine of GitHub.

Limits: the proof is about the program's MIR under the ARM64 Linux model. It says nothing about
the Mac or Linux executable. `main` prints, so its effects are not limited.
