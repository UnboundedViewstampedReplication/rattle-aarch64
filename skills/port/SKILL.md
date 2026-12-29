---
name: arm64-port
description: Work on the ARM64 port of Rattle - which installed command to use, what a proof covers, what a known failure means, and how to add a system call to the Mac layer.
---

# Working on the ARM64 port

This file adds to [AGENTS.md](../../AGENTS.md), the language skills ([Rattle](../rattle/SKILL.md),
[AnTT](../antt/SKILL.md)), the [Mac package's page](../../macos/package/dev/README.md) and the
[Linux checks](../../linux-arm64/README.md). Read installation there.

[check.py](check.py) runs the command blocks below from the root of a checkout. A block that it
doesn't run says why.

In the blocks, `KIT` is the installed Mac package's folder, `$(brew --prefix rattle-arm64)/libexec`,
and its `bin` is on `PATH`. On ARM64 Linux, `RATTLE` is the compiler and `LIB` the folder of its built
library crates. `OUT` is a new, empty folder.

## Commands on a Mac

Check the installation first. A build checks the proofs of the program and its libraries, so say
`--unproved` for a build with the baseline compiler or with `--quick` that no theorem covers:

```sh mac
rattle-mac --doctor
rattle-mac macos/hello.rt -o "$OUT/hello" --unproved --run
rattle-mac macos/hello.rt --unproved --quick -o "$OUT/quick" --run
```

`--prove` asks for a verdict on the program's MIR first. It checks the libraries too, which took about
an hour on an M2 Max, so check.py runs this block only with `--slow`.

```sh mac slow
rattle-mac macos/package/dev/host/project-example/app.crates --prove -o "$OUT/checked" --run
```

## Commands on ARM64 Linux

```sh linux
libraries="core os access heap global alloc std"
"$RATTLE" build --unproved --crate-name hello --output "$OUT/hello" \
    --library-crates core,os,access,heap,global,alloc,std \
    $(for c in $libraries; do echo "$c=$LIB/$c.rti"; done) hello=macos/hello.rt,core,std
"$OUT/hello"
python3 -B linux-arm64/process-control/check.py --rattle "$RATTLE"
```

Each folder of `linux-arm64/` has such a `check.py`, listed on its page.

## What a proof covers

| What was built | What is proved of the executable |
| --- | --- |
| `rattle-mac --unproved`, baseline or `--quick` | Nothing |
| `rattle-mac --prove` | The verdict is about the program's MIR. The Mac executable is outside the theorem |
| `rattle build --unproved` | Nothing |
| A proved build on ARM64 Linux | Contracts and proofs are checked, about the MIR. Apart from that check, the backend is proved to write bytes that are built from the program: a partial claim, for plain system calls and no foreign code, and not for several threads on real processors |
| The Mac layer's calls | Nothing: declarations are compared with the SDK, registers and stacks are measured |

Sources: the [compiler's page](../../rattle/README.md), the
[port's page](../../rattle/compiler/backend/aarch64/PORT.md#what-is-proved), the
[Mac package's page](../../macos/package/dev/README.md) and the
[declarations](../../macos/declarations/README.md). Those pages say more, and they are right where this differs.

## Failures that we have had

### `another build of antt wrote it`

**Looks like** this reason for not taking a cached part, or a file left by an earlier check.
**Means** that the cache or the interface file is from a different `antt` executable. Nothing is wrong
with the proof. **Run** the check with a cache of its own, `ANTT_CACHE_DIR=$(mktemp -d)`, or with
`--no-cache`. See [antt](../../antt/README.md).

### `the program has no allocator`

**Looks like** `no object defines global::extern-allocate; the program has no allocator` from a build
with `-O3 --whole-program --no-fallback` and all libraries listed. **Means**, the one time that we saw
it, that a function's stack frame was too large for O3: the message was wrong. **Run** the build with
`core` alone listed, which names the cause. With the compiler that check.py last ran, this program
gives the true message:

```sh linux fails="stack frame is too large"
"$RATTLE" build --unproved -O3 --whole-program --no-fallback --crate-name copies --output "$OUT/copies" \
    --library-crates core core="$LIB/core.rti" copies=macos/hosted/modes-example/copies.rt,core
```

### A recorded result turns red

**Looks like** `ValueError` with the name of a file, from a status script. **Means** that the file
changed after the run that its record holds. **Run** the scripts, then `git log` on the file that is
named:

```sh any
python3 -B arm64-evidence/wc/status.py
python3 -B arm64-evidence/ow/status.py
git log --oneline -3 -- arm64-evidence/wc/src
```

Then run the check that made the record again and record what it says. Don't replace the hash by hand.

### `raw_os_error` gives another number on a Mac

**Looks like** a program that compares error numbers and disagrees with its `rustc` build on the same
Mac, such as 111 against 61 for a refused connection. **Means** that a Rattle program on a Mac sees
Linux's numbers. It is not a fault. **Run**

```sh mac
python3 -B macos/observe/run.py errors --kit "$KIT"
```

### A run on a Mac never ends

**Looks like** a test with sockets that hangs once in many runs, one thread asleep in `read`.
**Means** a fault of macOS 27.3 that [we met](../../macos/repeat/README.md): a `read` can sleep on after
the other end's `shutdown`. **Run** the hung case alone, and the C program that shows the fault without
Rattle. `./lost-end 45` stops with `the reader still sleeps` and status 1 when the fault shows. With
`poll` before each `read`, as below, it wasn't seen:

```sh mac
cc macos/repeat/lost-end.c -o "$OUT/lost-end"
"$OUT/lost-end" 5 poll
```

## Adding a system call to the Mac layer

The [Mac layer](../../rattle/compiler/backend/aarch64/macos/README.md) answers Linux's call numbers.
To answer one more:

1. Add its `case` to `rat_linux_call` in `rattle/compiler/backend/aarch64/macos/shim.c`, or to the file of its family.
2. Ask what the table lacks. It names the call and each function, type and constant:

```sh syscall-before fails="has no row"
python3 -B macos/declarations/audit.py
```

3. Add those rows to `macos/declarations/darwin.tsv`, and raise the number of `call` rows that
   `test_audit.py` expects.
4. Add a case to `macos/frames/guest.c`: a `RUN` or `CHECK` line with the call's name, number and the
   answer that it must give.
5. Measure again, which writes `results.tsv`, and run both tests:

```sh syscall
python3 -B macos/declarations/audit.py
python3 -B macos/frames/frames.py -o macos/frames/results.tsv
python3 -B macos/declarations/test_audit.py
python3 -B macos/frames/test_frames.py
```

6. Bring the counts in the two READMEs up to date.
7. Run what GitHub runs on each push, once, on the final commit. It takes about 11 minutes, so
   check.py leaves it out:

```sh not-run
sh macos/ci.sh
```
