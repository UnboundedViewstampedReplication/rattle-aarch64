# A checked first example

[src/main.rt](src/main.rt) clamps a value between two bounds. Its contract says that the result
lies between them and is the value itself if that does. The automatic tactic proves it.

```sh
python3 -B macos/clamp/check.py PREFIX [--cache DIR]
```

`PREFIX` is an installed kit with the hosted compiler. The check proves the program, compiles it,
runs it and names the verdict's MIR from the build record. A
copy that promises `result < high`, and a copy whose body returns the value where it should return
the bound, are refused without leaving a program. A first run proves the whole standard library,
which takes long and several GB.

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
