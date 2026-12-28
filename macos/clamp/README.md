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

Limits: the proof is about the program's MIR under the ARM64 Linux model. It says nothing about
the Mac executable. `main` prints, so its effects are not limited.
