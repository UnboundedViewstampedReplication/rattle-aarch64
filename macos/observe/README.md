# Checks of built Mac programs

Each check builds what it needs with the installed Mac compiler, looks at the result or runs it,
and then shows that it refuses a planted fault. They are tests on one machine, not proofs.

```sh
python3 -B macos/observe/run.py CHECK --kit "$(brew --prefix rattle-arm64)/libexec"
```

`--kit` defaults to `RATTLE_KIT`, then to the `rattle-mac` on `PATH`. The checks need Python 3 and
the Xcode command line tools. They print the macOS build that they ran on. The results below are
from macOS 27.3 (26C62) on an M2 Max with kit 0.3.2.

## symbols

A program reaches Darwin's services by name, through the runtime's calls into `libSystem`. This
check reads the imported names of a built program, resolves each on the Mac as the loader would,
and fails on a missing name or on two names with one address. It found 136 names, all present and
all at distinct addresses. It refuses `_memmove` added to the list, which has the address of
`_memcpy`, and a name that nothing exports. The names that the [gate's model](../../arm64-evidence/wc/src/SystemGate.antt)
gives to a call, so far `getpid`, have to be among them, and a second name at such an address is
refused.

It also reads the calls that the [thread model](../../rattle/compiler/backend/aarch64/proofs/refinement/macrun/specs/Trusted.antt)
follows, places each on the `libSystem` names that the shim or the gate uses for it, and resolves
those and their `$NOCANCEL` and `__` variants: each has to be imported and present, and no address
may serve two of them. Names outside that set don't matter here. It prints the chip.

Limits: the gate's model names one call. Which name serves which call of the thread model is a table
in [symbols.py](symbols.py), written from the shim and not proved.
`dyld_stub_binder` belongs to the loader and is not resolved. Addresses hold for one run of one
build of macOS.

## syscalls

The programs are meant to reach the kernel only through `libSystem`. This check builds four of
them (`hello` and [threaded.rt](threaded.rt), each by the baseline and the quick compiler), reads
every aligned word of their executable segments and fails on an `SVC` instruction. A word is read
as a constant only in a section that doesn't hold instructions, such as `__TEXT,__const`. All four
had no `SVC` word at all. The check flags a fixture with one real `svc` and the same word as a
constant, and tells the two apart.

Limits: the four files examined, not other programs or `libSystem` itself. A constant inside a code
section, where Rattle keeps some of its data, would be reported as an instruction.

## overflow

The model of the processor relies on a stack overflow ending the process. This check runs a
program that recurses without end on a stack of 1 MiB, in a child that reports the address of the
trap. The child dies by `SIGTRAP` at the `brk #0` that the linker names `_overflow`, and at none of
the program's other `brk #0`. The same program 100 calls deep ends normally, and a division by
zero, which also traps with `brk #0`, is refused as not being the overflow.

Limits: baseline builds, one thread, the main thread's stack. The address of `_overflow` is read
from the linked ARM64 image that the same compiler and objects give, since the Mac file has no
symbols for the program. It says nothing about a signal that another process sends.

## errors

Darwin and Linux number many errors differently, and a Rattle program on a Mac sees Linux's. This
check makes 15 calls fail in [errors.rt](errors.rt) and the same calls with `libSystem` in
[errors.c](errors.c): paths that are missing, taken, too long or looping, empty non-blocking
sockets, positioned reads and writes of a pipe, a port in use and a refused connection. Each
Rattle number has to be Linux's for the error that C got, with the library's kind for it. All 15
agreed, 8 of them under another number than Darwin's. A C program with one call that fails for
another reason is refused.

A symbolic link that loops has no kind that a program can name, so the library says
`Uncategorized`.

Limits: these calls only, on the baseline compiler. Sockets and pipes go through `std::os::linux`,
and the kind is what `io::Error` gives the number.

## empty

A read or receive with no room must take nothing that Linux would keep. This check runs
[empty.rt](empty.rt) with 24 such calls: receives, peeks, reads and vectored reads of UDP and TCP
sockets with and without data waiting, each followed by a read of what is there, and reads of an
owned and a shared file, a directory and a write-only file. A socket read of nothing takes
nothing, and a receive of nothing takes its datagram, as on Linux. It links the program with the
Mac runtime of this checkout, so it tests the current `shim.c` with an installed compiler. Without
the runtime's case for sockets, `libSystem`'s `read` and `readv` take the waiting datagram in three
of the calls, and the check refuses that.

One difference stays: on an idle UDP socket, a receive or a peek of nothing answers 0 at once,
where Linux waits for a datagram.

Limits: these calls on the loopback, baseline build. The expected answers are Linux's as its
source gives them. They were not run on Linux here.

## widths

The atomics of one program reach memory by 8 to 64 bits. This check has two threads reach one
64-bit word, one with 32-bit and one with 64-bit instructions, on each half and in both
assignments of the widths: a message passed by a flag, two stores each followed by a load of the
other's, additions, and data in the other half of the flag's own word. The ordered forms are the
instructions that Rattle's code uses (`stlr`, `ldar`, `ldaddal`). The relaxed controls use `swp`,
`ldr` and `ldadd`, the unfenced ones `str`, `ldr`, and for additions a load, an add and a store.
[widths.c](widths.c) has the cases and [widths-results.txt](widths-results.txt) one run of
1,000,000 attempts per case. It needs no Rattle compiler.

No ordered case gave the forbidden outcome. The controls showed it for the crossed stores 253
times, and the unfenced additions lost updates. The controls of the two message cases never
showed it, so those ordered rows are no evidence of ordering here.

This is a test on hardware and no proof. A zero means that the run didn't see it.

## explain

Which generator compiled each function of an optimized program, and why one didn't. This check
builds [explain.rt](explain.rt) with Quick and with O3, gives every linked function its generator
and the first reason of each fallback from the compiler's notes, and links and runs the Mac
program. Quick leaves `app::wide`, which has a variable over 1 MiB, to the baseline generator, and
O3 compiles it. A note on a function that isn't linked is refused. The names come from the Linux
file of the same build, whose code is the Mac file's but for its system calls, and the check
compares the two.

```sh
python3 -B macos/observe/run.py explain --kit PREFIX
```

It needs a kit with `rattle-host`. Limits: the choice is what the compiler reports, not something
read from the instructions. A function that was inlined everywhere has no symbol and no row.

## paths

A program's calls leave through stubs that jump to what the loader put in a slot. This check reads
each stub of a built program and requires `adrp`, `ldr`, `br` through `x16`, a slot that the file
tells the loader to bind to that stub's own name, and no slot used twice. The stub changes no other
register, so the arguments arrive as they were. It reads that the runtime's gate sends the six
identity calls to their functions. Then it runs [paths.rt](paths.rt) with [record.c](record.c)
inserted, and requires that `write`, the mapping, the new thread, the sleep, the wait, the wake and
the exit ask `libSystem` for what the program asks. It refuses a stub of `write` that loads another
slot, and a gate that sends `getpid` to `getppid`.

It assumes that the loader binds each slot to the function of that name, at load or at first use,
that nothing writes the slots later, and that no library is inserted in normal runs. The program
can't be assumed to leave the slots alone by this check: they are in writable memory where the
linker binds on first use.

Limits: one program on one Mac, and it is a test. It doesn't cover the other calls of the
runtime's switch, or what `libSystem` and the kernel then do.

## barriers

Arm may move a plain load or store across a system call unless the kernel's path orders it. The Mac
runtime therefore has a `dmb ish` on both sides of each `mmap` and `munmap`, and one before each
`pthread_create`. This check links [paths.rt](paths.rt) with the runtime of this checkout, runs it,
and reads the linked words. It finds every direct branch to the stubs of the three functions in the
executable segments, requires each to be a call of the runtime's own code, and requires that each
function is bound once, for its stub. Between a call and its barrier there may be no branch and no
load or store. No direct branch may land behind the barrier and before the call. The runtime
has to make 3 calls of `mmap`, one of them for the initial stack, 3 of `munmap` and one of
`pthread_create`. It refuses the file with any one of the barriers or calls replaced by `nop`, and
with a branch that skips a barrier.

It assumes two things that it doesn't check. Of incoming jumps: no `br`, `blr` or `ret` lands behind
a barrier. Of execution: a processor that runs into the barrier runs the words up to the call, and
the call returns to the next word.

Limits: the words of one file, no proof. `mprotect`, `madvise` and `mach_vm_copy` are not looked at.
Neither are the threads and mappings of [hosted](../hosted) and [mir](../mir), which have runtimes of
their own.

## ordering

```sh
python3 -B macos/observe/run.py ordering --kit KIT
```

`KIT` is a hosted compiler (`bin/rattle-host` and its library). The check builds [ordering.rt](ordering.rt)
with the baseline generator, Quick and O3, each as a Linux file and as a Mac file, and reads in each the
instructions of the functions that do one atomic operation: an acquiring load, a `SeqCst` load, a release
store, a `fetch_add`, a `fetch_and` and a `compare_exchange`. It asks for the ordered instruction of the
right width that each generator's rule gives for the operation, the baseline's `dmb ish` before a
`SeqCst` load, and a path back to the compare-exchange of `fetch_and`. It refuses each file with that
barrier turned into `nop`, an `ldar` into a plain `ldr`, and the branch of the retry into `nop`.

The program starts a second thread: without one, O3 may make the updates plain, as
[its pass](../../rattle/compiler/backend/passes/atomics/README.md) proves it may.

Limits: a check of words, not a proof. These operations in one program; no misaligned access, no
atomics of the runtime's C. What each needs is written in [ordering.py](ordering.py) from the source and
the lowering rules, not read from the MIR.

## writer

The Mac writer makes no claim about these calls, so this check takes a linked program together with what
the writer read for it:

```sh
python3 -B macos/observe/run.py writer --program PATH --from image.elf   # a verified build
python3 -B macos/observe/run.py writer --program PATH --from image.s     # an ordinary or fallback build
python3 -B macos/observe/run.py writer --kit KIT                         # hello.rt, and controls
```

It prints which of the two it read. It requires the image segment to be that file's code, relocations
and, for an ELF image, the writer's stubs for `svc` aside; no direct branch from the segment to a stub of
`mmap`, `munmap` or `pthread_create`; no mention of the three in the assembly; and the rule of `image`
below for the whole program. With `--kit` a barrier left out of the runtime, with the assembly unchanged
and accepted by the writer, a name in the assembly, a call from the image, a static pointer and another
assembly are each refused.

A verified build keeps its ELF image with `build.py ... --prove -o PATH --keep-image image.elf` of
[the hosted driver](../package/dev/host/build.py). Measured on macOS 27.3 on a verified program that
starts a thread: 65404 words of code compared, 7 calls (3 of `mmap`, 3 of `munmap`, 1 of
`pthread_create`), each with its barriers; the same image linked with a runtime that lacks the barrier
before `mmap` is refused.

This is a check of each build, not a theorem about all builds. A library's text does branch to
`_pthread_create`, so the rule is about programs. It doesn't see what `image` below doesn't see: a branch
through a register to a computed or stored address, calls inside `libSystem` and the kernel, and code
loaded or written after the start.

## image

`barriers` looks at the calls it expects. This check reads a whole linked program and refuses every
other way to `mmap`, `munmap` and `pthread_create` that the file holds:

```sh
python3 -B macos/observe/run.py image --kit KIT                    # the runtime of this checkout, and controls
python3 -B macos/observe/run.py image --program PATH               # a program that you built
```

| Way | What is required |
|---|---|
| Definitions | The file doesn't define one of the three |
| Other names | It takes no other name of libSystem that maps memory, starts a thread or asks the kernel by number, and no `svc` is in its code |
| Lookups | Each `dlsym` call has a constant name that is none of these. Clang's availability check makes ten |
| Static pointers | No slot but the stub's is bound to one of them, and no pointer in the data holds the address of a stub or slot |
| References | No instruction takes or loads the address of a stub or slot (`adr`, `adrp` with `add` or `ldr`, `ldr` of a literal) |
| Calls | Each branch to a stub is a call with a full barrier on both sides, or before it for `pthread_create`, as under `barriers` |

With `--kit` it also builds [image.c](image.c) once whole, which passes, and once for each way above
and each barrier left out, which is refused for that reason.

Not covered: a branch through a register to an address that the program computes, or gets from the
system, or finds in memory that it wrote itself; what `libSystem` and the kernel call inside, such as
`malloc`'s own mappings and the system's threads; code loaded or written after the start; and the
rule reads the instruction patterns above, so an address that is built some other way is not seen.
It is a test of one file's words, not a proof.

## schedules

The words that the barrier schedules of
[apart](../../rattle/compiler/backend/aarch64/proofs/apart) are proved over are kept in
`RuntimeWords.antt`. This check links [paths.rt](paths.rt), reads the words around each call as
`barriers` finds them, and refuses if the file differs in anything but where a `bl` goes.
`RATTLE_WRITE=1` writes the file. Limits: the words of one file.

## silent

The runtime calls some of `libSystem` as if it asked the system for nothing: `__error` when a call
has failed, to read the error's number, `memcpy` where a contained panic's message is kept, and
string and memory helpers where the runtime starts a program. This check compiles the
[runtime](../../rattle/compiler/backend/aarch64/macos/shim.c) in its three forms and requires every
name it takes from `libSystem` to be listed, as silent or not. It resolves each silent one in its
own process and reads every instruction reachable from there, through branches, calls and the stubs
between libraries. It refuses an `SVC`, a branch whose destination is not in the code, and two
silent names at one address.

All 9 passed: `__error` is 7 instructions with no branch out. `getpagesize` is not among them,
because a path of it calls `sysctl`; the runtime uses it only next to calls that ask the system
anyway. The check refuses it, and planted functions with a request, a request behind a call, a
branch through a register and a second name.

Limits: this is a reading of one build of macOS, not a proof, and an `SVC` is the only request it
looks for, so a fault that the system serves, as on a new page, is not one. A path ends at a `brk`
and at the report of an overrun, which ends the process. The calls that print the runtime's own
diagnostics ask the system, as they must.

## methods

A `&File`, an `Arc<File>` and a `Box<File>` reach a file's services through implementations of their
own. This check builds one program that calls 15 cases of `Read`, `Write` and `Seek` on each of the
four kinds of file, records the program's own calls on files, and requires each case's calls to be
within its allowance, written beside the case in [methods.py](methods.py). It uses the compiler's
library and the Mac runtime of this checkout.

All 60 cases are within their allowances. Two things differ from a plain transfer: a read with no
room also calls `getsockopt`, and a vectored read or write of no buffers calls `fcntl` alone. 10 of
the 13 methods of the three traits are traced. `rewind`, `stream_position` and `seek_relative` are
unresolved on each kind. A library with an `fstat` planted in the vectored read of `&File` is
refused, in those cases only.

Limits: the services in the check's list, on an ordinary file of 8 bytes, without failures. It shows
what ran, not what else could. Kit 0.3.2's own runtime predates the `getsockopt` call.

## calls

[calls.tsv](calls.tsv) lists every call that a program can make through `std::os::linux`, 289 names,
with what there is for it on ARM64 Linux and on a Mac. For the Mac the check builds one program that
makes any one of them with empty arguments, runs it once for each, and records the calls that the
Mac runtime of this checkout doesn't answer. It requires the table to be what it found.

| | Linux | Mac |
| --- | ---: | ---: |
| Supported: answered, and a test program calls it by name | 52 | 35 |
| Partial: answered for some arguments only | 0 | 1 |
| Unavailable | 0 | 118 |
| Untested: answered or has a routine, and no test program calls it by name | 237 | 135 |

**What an unavailable call costs:** the program ends at once with status 125 and one line on standard
error. It gets no error number, so it can't try another way. No function of the standard library that a
test program uses leads to one, and `gettimeofday` is checked to be unavailable. `fchownat` and `fchown`, under
`chown`, `fchown` and `lchown` of `std::os::unix::fs`, are answered and checked by
[test_owner.py](../library/test_owner.py); no theorem covers them.

Limits: "answered" means that the runtime has a case for the call, not that its answer is Linux's.
On Linux it means that the ARM64 runtime has a routine for the name. The kernel may still refuse
it, and nothing here ran it. "Partial" is read from the runtime's source and finds only the cases
that stop the program for other arguments, not those that return an error. Tests are matched by the
names in their source, so a call that a test reaches through the standard library counts as
untested.

## gate

The [proof](../../rattle/compiler/backend/aarch64/proofs/refinement/linux) takes a system call to
change `x0` and nothing else, and a new thread to start with its parent's registers, but for `x0`
and the stack. On a Mac, a stub and [the gate](../../rattle/compiler/backend/aarch64/macos/gate.s)
do the call. This check reads the instructions of every stub and of the gate from two linked
programs, one by each linker, and runs them on names instead of values. It lets each C function
overwrite everything that Arm's procedure call standard lets it, and compares.

After the six identity calls, after every other call, and in a new thread, `x0` to `x15`, `x19` to
`x30`, the stack pointer, the flags and all 128 bits of `v0` to `v31` are as Linux would leave them,
and C finds the call's number and arguments in the thread's frame. The gate reads and writes only
that frame, nothing of the program's memory or stack. It refuses a copy of the program with one
restore removed. Until this check, a new thread did not get its parent's vector registers.

**Not covered:**

- `x16`, `x17` and `x18` are not kept. `x16` and `x17` hold nothing at a system call, and the
  compiler doesn't use `x18`, which macOS may clear at any moment.
- The C functions are taken to follow the procedure call standard and to write nothing in the frame
  but the result.
- The frame's address: that the thread's slot holds it is checked by the runtime as a thread starts.
- A call that doesn't come back (`exit`, a thread's end), a library's first call on a thread
  (`rat_adopt`), and signals.
- This reads two programs built by one compiler on one Mac. It isn't a proof in the proof system.

## epoll

`epoll_create1`, `epoll_ctl` and `epoll_wait` of sockets now work in a Mac program, on a kqueue
([epoll.h](../../rattle/compiler/backend/aarch64/macos/epoll.h)). This check builds
[one program](epoll.rt), runs it on the Mac and compares 34 answers with
[what it printed on ARM64 Linux](epoll-linux.txt): add, modify and delete, the errors of a missing or
doubled registration, level, edge and one-shot events, timeouts, a wait ended by another thread and a
peer that goes away. A copy of the runtime whose one-shot stays armed is refused.

A second [program](epoll-waiters.rt) has two threads wait for one event each while one write makes two
registrations ready: both return, and without the wake for the next waiter one is left waiting. On
ARM64 Linux (kernel 7.0.14, 4 KiB pages, a compiler built from commit d30c09d41e) 50 of 50 runs gave
`two waiters: 1 2` in all five rounds.

**Limits:** sockets only (a pipe or another epoll set gets `EPERM`, as a regular file does on Linux);
a signal mask for the wait gets `ENOSYS`, and `epoll_pwait2` isn't there; `EPOLLPRI`, `EPOLLEXCLUSIVE`
and `EPOLLWAKEUP` get `EINVAL`; a set can't be duplicated or passed on; a registration goes with the
number that is closed, not with the last copy of the file; each wait asks every registration.

## statics

This check builds [statics.rt](statics.rt), which has initialised data, zeroed data and statics
that point to other statics, to the ELF image that the writer reads, and links it with
`rattle-native` of this checkout. The Mac file has to hold the image's read-only and initialised
bytes, its zeroed part as zero-fill of at least that size, and the same relocated slots, each
pointing to the same object and offset. Objects are named by the image's symbols. Two running
processes at different slides have to show every static at one slide and the same pointers by
object and offset.

```sh
python3 -B macos/observe/run.py statics --kit PREFIX
```

It refuses a copy whose first pointer is redirected, naming it as `app::POINTERS+0x0 points to
app::DATA+0x8, not app::DATA+0x10`, and that copy's run too, and a copy with one changed byte.
The last run compared 64 KiB of read-only and 12 KiB of initialised bytes and 437 relocated slots.

Limits: one program, built by the bootstrap compiler without optimization. Data without a symbol
is named by its offset in its part. The running processes show the addresses that the program
prints, five pointers, not all of memory. The relocations are applied by the program's own start,
which this check doesn't read.

## futures

This check compiles [the program](../../rattle/tests/language/futures/sent) of futures, closures
and threads, in the crates `app` and `jobs`, with the baseline generator and with `-O3`, and links
both with `rattle-native` of this checkout. In each Mac file, every code pointer that the file
relocates in data, where the futures' and closures' tables are, has to be the start of a function.
No direct branch or `adr`/`adrp`+`add` of a reached function may go inside another function. Every
application function has to have the image's words. The functions of the image are counted apart:
application, library, and the runtime, which is trusted.

```sh
python3 -B macos/observe/run.py futures --kit PREFIX
```

| | baseline | -O3 |
|---|---|---|
| Code pointers in data (application) | 371 (62) | 124 (63) |
| Application functions compared, reachable | 100, 75 | 76, 76 |
| Library functions | 468 | 128 |
| Trusted runtime functions, 122 of them table entries | 137 | 137 |

It refuses a copy whose first pointer to an application future's `poll` goes 4 bytes into it.

This is a test of one program and no proof: the program has no proofs, and no theorem covers these
files. Reachable is from `main` and from every function that data points to, which is more than
what runs. Addresses that are computed in another way, such as from a table of offsets, aren't
read. The runtime in the image and the Mac runtime beside it, which calls `libSystem`, are
trusted: threads, their waits and wakes, memory and start-up. The program polls its futures in its
own loop with a waker that does nothing, so there is no executor or event queue to trust.

## frames

Whether two locals get the same place in a frame. [frames.rt](frames.rt) has three arrays of 512
bytes in one function. The compiler has no switch for reuse, so the program with all three alive
to the end is the frame without it. The check reads each frame's size from the function's own
words in the Mac file and runs the program, which compares the sums through every array.

```sh
python3 -B macos/observe/run.py frames --kit PREFIX
```

| Bytes of frame, the three arrays being 1536 | baseline | Quick | O3 |
|---|---|---|---|
| One after another, each in a block | 768 | 528 | 544 |
| All alive to the end | 1792 | 1536 | 1552 |
| One after another, without blocks | 1792 | 1552 | 1568 |
| The first kept by its address, the others in blocks | 1280 | 1040 | 1056 |

All three generators share a place between arrays whose blocks don't overlap, and keep apart
those that do, an array whose address is still held among them. None shares on the last use
alone: without blocks the frame is as large as with all three alive. The check flags an expected
size that is off by 16.

Limits: arrays of one size whose addresses are passed to other functions, in one program. Smaller
locals may be kept in registers or shared by other rules. The sizes are those of kit 0.3.2. x86
was not measured.

## File and socket calls against stand-ins

```sh
python3 -B macos/observe/doubles.py
```

A small program makes `openat`, `read`, `write`, `lseek`, `fstat`, `close`, `socket`, `bind`, `listen`, `accept`,
`connect`, `sendto`, `recvfrom` and `shutdown` through the gate with the stub that the compiler writes. It is
linked with `shim.c` and `gate.s` as `link.sh` builds them, and with a stand-in for each libSystem function.
A stand-in records its arguments and whether the stack is aligned to 16 bytes, then overwrites x1 to x17, the
vector registers that C may change and the flags. Each call succeeds once and fails once. The check compares
the arguments, the result or the Linux error number, the memory written and every register that Linux keeps.
It has to refuse a runtime that drops a call, one that goes around libSystem, one that calls another function
and a gate that leaves a register unrestored. It passed on macOS 27.3, M2 Max, with Apple clang 21.

Not covered: what the real functions do, other calls and other arguments of these, x18, threads, signals, and
the runtime that `rattle-native` carries, which is built from the same two files with a startup of its own. It
is a test of one build, not a proof.

## layouts

The shim writes AArch64 Linux's `struct stat` (128 bytes) and `struct epoll_event` (16 bytes) itself.

    python3 -B macos/observe/layouts.py

On a Mac it builds [layouts.c](layouts.c) against the shim and checks, on a file, a directory, a link,
a fifo, a socket and a device: every field of `struct stat` at the offset and width that
[layouts-linux.txt](layouts-linux.txt) gives, the bytes between them zero and none written past them;
`struct epoll_event`; the epoll flags, the flags of `fstatat`, the file types and the device numbers;
`maxevents` -1, 0, 1, the largest and one over. It then changes three conversions in copies of the shim,
one at a time, and each is found by its field. On AArch64 Linux the same command checks that the headers
and the kernel still give the saved lines.

Assumed: that the Mac's `stat`, `fstatat`, `poll` and `kevent` say what is so. Limits: `statx` is not
checked; `EPOLLERR` is compared by number only; Linux refuses the largest `maxevents` with `EFAULT` for
a buffer near the top of user space, as on the stack, and the shim does not; these runs are of the C
shim, not of a compiled Rattle program, and are tests, not proofs.
