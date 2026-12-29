# Checks on ARM64 Linux

Each folder holds a program and one command that builds it, runs it and then shows that the check
refuses a planted fault. They need an ARM64 Linux machine with glibc, a C compiler, Python 3 and a
built Rattle compiler with its library crates (`--library`, by default `built/` beside the compiler
or `bazel-bin/library`). [common.py](common.py) runs the compiler's steps and links with the C
compiler, so each program is a dynamic position-independent executable. No proof is checked, and no
theorem covers these executables. They are tests, not proofs.

The results below are from kernel 7.0.14 with 4,096-byte pages, glibc 2.39 and gcc 13.3, in a
container in a virtual machine on an Apple Silicon Mac, with the compiler of commit d30c09d41e.

## All of them on GitHub

[The workflow](../.github/workflows/linux-arm64.yml), started by hand with all jobs or one of them,
builds the compiler of a pinned revision on an ARM64 Linux machine, without proofs
([ci/build.sh](ci/build.sh)), and runs the checks added since the results below as steps of their own,
so that one failure doesn't hide another, with the hour of mixed work as a job by itself. It also runs
the proof checks listed in [ci/proofs.txt](ci/proofs.txt) with the pinned revision's AnTT, each as a job
of its own over an AArch64 view of the checkout ([ci/view.sh](ci/view.sh)); a new check is one line
there. Its reports list each outcome.

Two more jobs run only when they are chosen. `intel` builds the x86-64 compiler of the checkout and of a
base commit, has both write [three programs](ci/intel-programs.sh) and compares the bytes, then runs the
[command line's tests that need no proof](ci/intel-tests.txt). `checker` runs
[AnTT's unit tests](checker-tests/README.md) on ARM64 Linux. Not yet run on Linux.

## Processes

```sh
python3 -B linux-arm64/process-control/check.py --rattle PATH
```

[process.rt](process-control/process.rt) starts children with `fork`, replaces them with `execve`
and waits with `wait4`, all declared as C functions. It checks an inherited descriptor and one
closed by `O_CLOEXEC`, the arguments and the environment that the new program gets, a missing and a
non-executable file, waits for one child and for any, and the raw status of exits and signals. Its
34 lines match [the same program in C](process-control/reference.c) and the expected statuses at the
baseline, dev and `-O3 --no-fallback` levels. With the private pipe left open across `execve`, the
check refuses the child's answer.

Limits: the calls are glibc's, not the library's own system calls, and the standard library has no
way to start a process. The parent has one thread. A child that Rattle starts inherits an ignored
`SIGPIPE`, which the program here doesn't test.

## A static executable's memory

```sh
python3 -B linux-arm64/elf-mapping/check.py --rattle PATH
```

A program built without foreign code is a static position-independent executable that relocates
itself. [check.py](elf-mapping/check.py) reads the file, derives the pages that each segment should
have, then reads the maps and the memory of the running program once it is waiting. Every page of
the three segments has its segment's rights and backing. Code and constants equal the file byte for
byte. Each `R_AARCH64_RELATIVE` word equals the load address plus its addend. Every other word of
writable memory that differs from the file, or from zero, lies in an object of the symbol table, and
the check lists those objects with their counts, as what startup wrote. No page is both writable and
executable, and the stack isn't executable. It does this at the baseline, dev and
`-O3 --no-fallback` levels. A changed code byte, a writable code segment, a changed addend and an
unnamed write are each refused.

Limits: one program, at one moment after startup, so a write that restored a value doesn't show.
Memory that the runtime maps elsewhere isn't compared, only checked for writable and executable
pages. The file has no `PT_GNU_RELRO`, so relocated words stay writable.

## A dynamic program with a C library

```sh
python3 -B linux-arm64/dynamic-glibc/check.py --rattle PATH
```

[hosted.rt](dynamic-glibc/hosted.rt) links [a local shared library](dynamic-glibc/host.c) into a
position-independent executable that glibc's loader starts. It checks the arguments and the
environment, thread-local storage in C and in Rattle on the main thread, on spawned threads and on a
thread that C started, a struct by value, `qsort` with a Rattle callback, and leaving by returning
from `main` and by `exit`, with C's `atexit` handler and destructor. It does this with every crate
compiled by the baseline generator and at `-O3 --no-fallback` as one whole program. With the
library's counter shared between threads, the check refuses the counts.

The same check cross-builds on an Apple Silicon Mac, with a running ARM64 Linux container that has
gcc, glibc and readelf:

```sh
python3 -B linux-arm64/dynamic-glibc/check.py --rattle KIT/bin/rattle-host --container NAME
```

`KIT` is the installed Mac package's folder. Its `rattle-host` runs on the Mac and writes Linux
code: it compiles the library from this repository's sources, the program and the object that names
its imports, the container's gcc makes the C library and the image, the Mac links, and the program
runs in the container. Measured on macOS 27.3 with the compiler of kit 0.3.2. It leaves a folder in
the container's `/tmp` and names it.

Limits: `rattle build` refuses C imports, so [common.py](common.py) runs the steps and the C compiler
links, as [the calling guide](../rattle/compiler/backend/abi/ffi/README.md#building) describes.
Without a container the Mac has no AArch64 Linux C compiler or glibc here.

## Libraries beside a moved program

```sh
python3 -B linux-arm64/shared-libraries/check.py --rattle PATH
```

A program needs [two](shared-libraries/one.c) [libraries](shared-libraries/two.c), and the first
needs the second. The program's search path is `$ORIGIN/../lib` and the first library's is
`$ORIGIN`, both as `DT_RUNPATH`. The check builds `bin/` and `lib/`, moves the whole tree to a path
with a space, and runs it from an unrelated directory that holds other files with the libraries'
names, with no environment but `LD_DEBUG=libs`. The program's own maps and the loader's account both
show the two files beside the program, also when it is started through a symbolic link, at the
baseline and `-O3 --no-fallback` levels. A search path fixed when linking, and a library taken away,
are each refused by the loader.

Limits: the paths are given to the C compiler, since the program is linked by it. A set-user-ID
program ignores `$ORIGIN` in some cases, which isn't tested.

## A shared library for C

```sh
python3 -B linux-arm64/c-libraries/check.py --rattle PATH
```

[sums.rt](c-libraries/sums.rt) exports two C functions, one over a table of pointers. The C compiler
links the generated `imports.o` into a shared object, and `rattle link --image` adds the Rattle code.
The check wants the same bytes from a second build, the soname, exactly the two exports, no segment
both writable and executable and no text relocation. A C program linked against the library calls it
from five threads, and another loads it with `dlopen` and `dlsym`. The shared object without the
Rattle link must not work.

It passed on an ARM Linux machine of GitHub at the baseline, dev and O3 levels
([run 52349776217](https://github.com/parasxos/rattle-arm64/actions/runs/52349776217)).

Limits: the library can't be unloaded, the file holds one Rattle library, and there is no static
archive. No proof is checked.

## The C calling convention

```sh
python3 -B linux-arm64/c-abi/check.py --rattle PATH
```

[shapes.rt](c-abi/shapes.rt) exports the functions of [abi.h](c-abi/abi.h) and also has C compute
each of them. They cover narrow and stack integers, floating-point and mixed registers running out,
floating-point structs, large and odd structs, `u128`, `bool`, slices and the preserved registers.
The reference is the same C program with every function written in C, and the output must be equal
at the baseline, dev and `-O3 --no-fallback` levels. A copy that swaps two struct fields must differ.

It passed on an ARM Linux machine of GitHub, 18 lines equal at each level
([run 52349776217](https://github.com/parasxos/rattle-arm64/actions/runs/52349776217)).

Limits: Linux only so far. No callbacks through function pointers, variadic functions or unwinding, and
one thread. No proof is checked.

## A static Linux program built on a Mac

```sh
python3 -B linux-arm64/static-cross/build.py --kit KIT app.rt -o app
python3 -B linux-arm64/static-cross/check.py --kit KIT --container NAME
```

`KIT` is the installed Mac package's folder. [build.py](static-cross/build.py) has its
`rattle-host` compile the library it ships and `app.rt` to a static ARM64 Linux executable, with no
Linux toolchain and no container. [check.py](static-cross/check.py) builds a hello and a program
with eight threads and a lock at the baseline, dev and `-O3 --no-fallback` levels. Each file is a
position-independent AArch64 executable with no interpreter, one segment each of R, R+X and R+W, and
a stack that isn't executable, and each runs in a running ARM64 Linux container with the expected
output. A copy whose code segment is also writable is refused. Measured on macOS 27.3 with the
compiler of kit 0.3.2 and Linux 7.0.14 with 4,096-byte pages. It leaves a folder in the container's
`/tmp` and names it.

Limits: programs without C or Rust functions. No proof is checked, and no theorem covers the
executable.

## What a driver session does again after an edit

```sh
python3 -B linux-arm64/session.py
```

The session is that of the compiler's driver, one per crate, which the Mac kit has no program to hold.
Upstream's `compiler/driver/tests/reruns` moves three crates from one version to an edited one in the same
sessions and prints the functions that it checked and compiled again. The script runs it on the ten edits of
`tests/programs/separate/edits.sh`, holds the lists against [session-expected.json](session-expected.json) and
requires the session's objects to equal those of a fresh process on the edited sources.

A changed body is checked and compiled again alone. A new private field reaches the crates above: after one in
`Tally` it compiles `b::baseline` again, and after one in `Pair` three functions of `c`. A changed proof or
comment does nothing again. A changed inline body of `a::max` compiles `a::max` alone, and the objects still
equal a fresh build's. A list that leaves out `b::baseline` is flagged. Linux ARM64 with Bazel, in the
container described above. It is a test of these edits, not a proof.


## The same files with 4, 16 and 64 KiB pages

[pages/check.py](pages/check.py) builds the five programs that `page_sizes.sh` names (`hello`, `mutex` for threads,
`deep` and `stacks.rt` for stacks, `remap.rt` for remapping), runs them on the runner's own
4 KiB kernel, and then runs those files in QEMU under pinned kernels with 4, 16 and 64 KiB pages, with
[page_sizes.sh](../rattle/compiler/backend/aarch64/link/tests/page_sizes.sh), each with three stack limits. It passes if every run
exits with 0 and prints the same on each kernel. A kernel package whose SHA-256 differs is refused. Control: a C program linked
for 4 KiB pages only has to run with 4 KiB and be refused with the larger sizes.

```sh
gh workflow run linux-arm64.yml -f jobs=pages
```

[record.json](pages/record.json) is the one of GitHub run 52405684493 (29 December 2026, the checkout of `a3a11ebd97`,
the compiler of `7114c55084af`):

| kernel | pages | CPU | runs that exited with 0 and printed the same | the control |
| --- | --- | --- | --- | --- |
| 7.0.0-1020-azure, the runner's own | 4 KiB | hardware (Neoverse N2), in a virtual machine | 15 of 15 | runs |
| 6.8.0-149-generic | 4 KiB | emulated by QEMU | 15 of 15 | runs |
| 6.12.122+deb13-arm64-16k | 16 KiB | emulated by QEMU | 15 of 15 | segmentation fault |
| 6.8.0-149-generic-64k | 64 KiB | emulated by QEMU | 15 of 15 | segmentation fault |

All four ran the same five files. No 16 KiB kernel ran on a hardware CPU, and no run was on a machine without a
hypervisor.

The record has the files' hashes, each kernel's release and page size, and each run's status and output. Limits: only the
first run is on a hardware CPU, and that one is in the runner's virtual machine. The QEMU runs emulate the CPU. It runs these
programs, not the whole test set, and it is a test, not a proof.

## What a clean and a seeded build cost

[ci/cost.sh](ci/cost.sh) runs the clean build (stages 0 to 3 of `bootstrap.sh` and the library, no proofs) and then the build
from the Mac's saved MIR, on one machine, each under [ci/measure.py](ci/measure.py): wall time, peak memory, peak disk use and
the machine. The second compares its compiler with the first's.

```sh
gh workflow run linux-arm64.yml -f jobs=cost
```

One run on an Apple M2 Max (macOS 27.3), in a Linux 7.0.14 ARM64 container with 12 CPUs and 31 GiB, both builds held to 8
of them, source 7114c5508:

| Build | Wall time | Peak memory | Peak disk | Result |
|---|---|---|---|---|
| Clean: stages 0 to 3 and the library | 17,801 s | 11,816 MiB | 40,574 MiB | compiler 628bfa60ef69 |
| From the Mac's saved MIR | 204.2 s | 818 MiB | 3,654 MiB | 214 of 214 objects equal, same compiler |

Other builds shared the machine: the load average had a median of 11 and a peak of 51 during the clean build, and was 15 to 22
during the seeded one. The two ran some hours apart.

Limits: one run of each, so the times are not a benchmark. Seeding covers less than the clean build does, so their times don't compare as two ways to the same result. Memory is
a sum of resident sets sampled twice a second, and disk is the growth of the file system's used space. The clean build runs
first, on an idle machine; the seeded one runs after it.

## A program proved on a Mac, run on Linux

[mac-verdict/check.py](mac-verdict/check.py) proves [macos/clamp](../macos/clamp) on a Mac with the hosted compiler, whose
verdict writes the program's MIR and its ARM64 Linux executable. A receipt names the hashes of the compiler, the MIR and the
executable. A Linux container gets the files, [receive.py](mac-verdict/receive.py) checks the two hashes and runs the program.
Controls: a changed byte in the MIR or the executable is refused there, and a copy that promises too much gets neither an
executable nor a receipt.

```sh
python3 -B linux-arm64/mac-verdict/check.py KIT --container NAME [--cache DIR]
```

`KIT` has `bin/rattle-host` and `share/rattle`. Limits: the proof is about the MIR under the ARM64 Linux model, not about the
executable. The receipt isn't signed, and the Linux side can't check which compiler made the files: it finds a change on the
way, not a forgery. The Linux host is a container on the same Mac. A first run proves the standard library, which takes long.

## Programs made on a Mac, carried to Linux by digest

```
python3 -B linux-arm64/mac-release/release.py local KIT CONTAINER DIR THERE
```

On an Apple Silicon Mac, KIT is an installed package and CONTAINER a running ARM64 Linux container with
gcc and python3. The Mac builds static programs at baseline, dev and strict O3, the proved program of
`macos/clamp`, and the objects of a dynamic glibc program. Linux makes the C library and the images from
them, the Mac links, and Linux runs everything. No C compiler runs on the Mac.

Every stage writes `receipt.json`, which names each target and the SHA-256 of each of its files, and the
next stage is given the receipt's own SHA-256. A target that isn't built stays in the receipt with its
reason and is printed as skipped: musl, shared libraries beside a program, and libraries for C. The
proved program is skipped with a package that has no `share/rattle/host`. The controls change one byte of a
program, leave a target out of the receipt and name another digest: each is refused.

The jobs `release-objects`, `release-image`, `release-link` and `release-run` of the GitHub workflow are the
same four stages (`jobs=release`), with the published compiler 0.3.0, which skips the proved program.

## Whole-program O3 with no fallback

```
python3 -B linux-arm64/whole-program/check.py KIT CONTAINER THERE
```

On a Mac with an installed package KIT, a running ARM64 Linux container CONTAINER and a new folder THERE
in it. A program of three crates, `marks`, `tally` and `app`, that call each other and use the seven
libraries is built for Linux at baseline and with `-O3 --whole-program --no-fallback --notes`. Both files
run in the container and have to give the same status and output, which the check also works out itself.

No build prints a record of its mode, so the check reads it from the two files: at baseline
`marks::score`, `tally::add` and `tally::largest` are called from other crates, and at O3 none of them is
left. The check also prints every call of the three crates into another crate at baseline, with what the O3
file shows of it.

Each library is reached by calls that start in the three crates:

| library | reached through |
|---|---|
| `core` | `app::main` calls `core::iter::iterator::Iterator::collect` |
| `os` | the thread local's `access` function calls `os::thread_local::replace` |
| `access` | macros only, so no function of its own: `tally::add` calls `tally::impl-LAST-LocalKey::replace`, which `access::thread_local!` wrote |
| `heap` | the worker's `Box::new` leads to `heap::alloc::impl-Allocator-for-Heap::allocate` |
| `global` | the same chain goes through `global::extern-allocate` |
| `alloc` | `app::main` calls `alloc::boxed::impl-Deref-for-Box-T-A::deref` |
| `std` | `app::main` calls `std::fmt::printing::impl-Printer-2::display` |

The controls offer the baseline file
as the O3 one, and build a program that O3 compiles only at its second try: with `--no-fallback` it is
refused and leaves no file. `--no-fallback` refuses a second try; a single function that a pass leaves
as it was is only named, by `--notes`. Nothing is proved.

## A dynamic program under musl

```
python3 -B linux-arm64/musl/check.py --rattle PATH
```

On ARM64 Alpine with gcc, musl-dev, binutils and python3, which is what the job `musl` of the GitHub
workflow sets up (`jobs=musl`; it isn't part of `all`). The program and the C library of
[dynamic-glibc](dynamic-glibc) are built with musl's gcc at baseline and at strict O3. Each file has to
name `/lib/ld-musl-aarch64.so.1` and musl's C library, and print and leave as it does under glibc. The
controls give the library one counter for all threads, and tell the program to use glibc's loader: both
are refused.

The image is pinned by digest (alpine 3.25.1, linux/arm64). The packages come from Alpine's mirror and
are not pinned; the job's log lists them with their versions. The compiler is the pinned build, itself a
static musl program. No proof is checked, and nothing is linked against musl statically here.

