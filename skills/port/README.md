# Development skill for the port

[SKILL.md](SKILL.md) has the commands, what a proof covers, the failures that we have had and the steps
for a new system call. Check its command blocks with

```sh
python3 -B skills/port/check.py --kit "$(brew --prefix rattle-arm64)/libexec"   # on a Mac; --slow adds --prove
python3 -B skills/port/check.py --rattle PATH                                   # on ARM64 Linux
```

Last run: the Mac blocks and the system call steps with the 0.3.2 package on macOS 27.3, M2 Max. The
Linux blocks with a compiler built from commit d30c09d41e in a Linux container on that Mac (4 KiB pages,
gcc); it isn't an installed package. `sh macos/ci.sh` and, without `--slow`, the proved build are not run.
