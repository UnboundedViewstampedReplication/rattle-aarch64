# The runtime on AArch64

This is the twin of `compiler/backend/runtime`. It has the same crate name and the same public items, so the crates that use the runtime compile unchanged. It makes the start code and a routine for each system call, as AArch64 instructions. The build does not prove it yet (`proved = False`): the contracts and proofs are here, and the only 2 open goals are those of `finished` in `src/lib.rt`.

The language keeps the x86-64 system call interface. Each call is named by its x86-64 call, and its routine does what that call does on x86-64. `src/calls.rt` gives each call the AArch64 number that answers it, and says what else its routine does:

- A call that has an AArch64 number is made as it is, with its `u32` arguments cleared in their upper half.
- A call that AArch64 lacks (`open`, `stat`, `poll`, `pipe`, `mkdir`, `rename`, `time` and the rest) is made by the call that stands in for it, usually an `*at` form with the working directory.
- A call whose flags or structure differ is turned in the routine: the open flags (`O_DIRECT`, `O_LARGEFILE`, `O_DIRECTORY`, `O_NOFOLLOW`), `struct stat`, `struct epoll_event`, the older `getdents` records and `struct semid64_ds`.

The start code, `spawn`, the clock and the helpers for hosted code are ports of the x86-64 ones with the registers of `PORT.md`. The vDSO is read for `__kernel_clock_gettime`, which `clock_gettime` calls when the start code found it, and otherwise makes the system call. `clock_getres` is a system call, as on x86-64. A library start doesn't look for the vDSO, as on x86-64.

## What the theorem leaves out

The aarch64 theorem covers the 261 calls of 301 that the routine passes to Linux with only the number and the width of the arguments changed (forms 0 and 1 of `specs/Calls.antt`). These 40 are built and tested, but not covered: `open`, `openat`, `openat2`, `dup2`, `stat`, `lstat`, `fstat`, `newfstatat`, `access`, `readlink`, `getdents`, `rename`, `unlink`, `mkdir`, `rmdir`, `link`, `symlink`, `mknod`, `chmod`, `chown`, `lchown`, `utime`, `utimes`, `futimesat`, `pipe`, `pipe2`, `eventfd`, `epoll_create`, `inotify_init`, `epoll_wait`, `epoll_ctl_add`, `epoll_ctl_mod`, `time`, `getpgrp`, `semctl_stat`, `fcntl_getfl`, `poll`, `select`, `epoll_pwait`, `epoll_pwait2`. A program that may make one of them is outside the theorem.

The reason is the trace. It names the call that the program made, and Linux sees only the registers. Two calls of the language can become one request: `pipe(fds)` and `pipe2(fds, 0)` are both `pipe2(fds, 0)` to Linux, so the model can't say which of the two the program's trace should show. `dup2` and `dup3`, `open` and `openat`, `time` and `clock_gettime` are the same. Covering them needs the theorem's trace to be stated up to "this request stands for that call".

## Where it differs

- **Bad pointers.** Where a routine reads or writes the program's memory itself, a bad pointer stops the program with `SIGSEGV`, where Linux would give `EFAULT`. This is so in the calls that turn a structure or a time: `stat`, `lstat`, `fstat`, `newfstatat`, `getdents`, `epoll_wait`, `epoll_pwait`, `epoll_pwait2`, `epoll_ctl`, `poll`, `select`, `utime`, `utimes`, `futimesat`, `time`, `openat2` and `semctl_stat`.
- **Epoll.** Linux writes 16-byte events, and the program's buffer holds 12 bytes each, so the events go through a buffer of the routine's own, and are packed. For a count of up to 128 that is 2 KiB of stack. For a larger one it is a mapping of 16 bytes a event, made by the runtime's `map` and ended by its `unmap`, so that Linux gets the count that the program gave and may return every event, as on x86-64. If there is no room for it, the count is lowered to 128. A count above x86-64's largest (178956970) is passed on, and Linux refuses it with `EINVAL` after it has looked up the descriptor, as there. One above AArch64's largest (134217727) and not above x86-64's is lowered to it.
- **`select`, `utimes` and `futimesat`.** They turn the time as x86-64 does (`fs/select.c`, `fs/utimes.c` of Linux 6.18). `select` carries microseconds of a second or more into the seconds, with C's signed division, and writes the timeval back unless Linux refuses the time. `utimes` and `futimesat` refuse microseconds of a second or more, or below zero, with `EINVAL`, before they look at the path.
- **`openat2`.** It copies the `open_how` to the stack to turn its flags. It refuses one of more than 256 bytes with `E2BIG`. The structure has 24 bytes in every kernel so far.
- **The vDSO.** The lookup keeps the x86-64 checks, but the section of dynamic entries may start anywhere in the first page. The AArch64 vDSO has it at 0xce0, past the half page that x86-64's rule allows. Every read is still checked to stay in that page, and so is the section's end.
- **Numbers of the language, and the runtime's own.** The language takes x86-64's 47 bits (`Budget.antt`, `Stubs.antt`), and where it states a number the runtime does as it says, though this Linux has a 48-bit user space and would allow more: `spawn` refuses a stack size above 2^47 - 8192 without asking Linux, since the language counts it as zero (`bytes_for`); `spawn` then returns false, as it does for a mapping that Linux refuses, and only a trace of system calls shows that no `mmap` was made. And `remap` grows a mapping only below 2^47 - 8192 less its new size, or below the stack pointer. These are `LANGUAGE_BYTES`. Where the choice is the runtime's, it is AArch64's `ADDRESS_SPACE_BYTES` of 2^48: a stack size is lowered to it before the sum with the thread locals and the reserve, so that the sum can't wrap, and the room for tables is at most that.
- **Stack limit.** The most that the start code trusts `RLIMIT_STACK` for, `MAX_STACK_BYTES`, is a sixth of 2^48 less the guard gap, the stack's two random shifts and the heap's, about 43 TiB. On x86-64 it is the same of 2^47 less a page, about 21 TiB. The numbers are those of the kernel's model (`X86User.Abi.Limits` of `model/a64-linux`).
- **Before `main`.** On x86-64 the last system call of the start code, the one that ignores `SIGPIPE`, empties the store buffer, which the proofs of the start need before `main`. A `svc` is no barrier on AArch64, so a `dmb ish` follows it.
- **Pages.** They have 4096 bytes, and a huge page 2 MiB.
- **System V IPC.** Only `semctl_stat` turns its structure. The `msqid64_ds` of `msgctl_stat` is the same on both machines.
- **Kept as x86-64 has it.** `ppoll`, `pselect6` and `epoll_pwait` pass their arguments on, so the size of the signal set that the language's signatures leave out is whatever the caller's register holds. `remap` keeps its check against the stack pointer.

## What was checked against what

The kernel headers in the build container are those of AArch64 only (`linux-libc-dev` 6.8). Against them:

- The AArch64 number of every call but six. Calls 463 to 469 aren't in those headers, and keep their number on every architecture.
- The AArch64 open flags, `struct stat`, `semid64_ds` and `msqid64_ds`, `AT_*`, the `mmap` and `madvise` constants, `RLIMIT_STACK`, `SA_RESTORER` (so `struct sigaction` has the same four words as on x86-64), `AT_SYSINFO_EHDR`, `EM_AARCH64` and the errno values.
- The packing of `struct epoll_event`: `linux/eventpoll.h` packs it on x86-64 only.

The x86-64 side isn't in those headers. Its layouts, `struct stat`, `struct semid64_ds`, `struct epoll_event` and the old `getdents` record, were checked against the 6.18 tag of the public kernel tree, and `theory/translate` says which files (on 2026-12-21). The sizes (144, 12, 104 and 120) are also those that `library/std` and `logic/linux/signatures/src/Shapes.antt` use.

## Stack

A routine uses at most 2 KiB of stack, which is what a routine of the `epoll_wait` calls keeps there. One that reads the clock uses 16 bytes and then whatever the vDSO uses, up to a page. The reserve of 4112 bytes below the stack's limit covers both.

Nothing lies below `sp`. AArch64 Linux has no red zone: a signal's frame is built at `sp`, so a routine that kept its scratch below it could find a handler's frame there. The routines of `wait`, `report` and `spawn` lower `sp` by 16 first, and put it back before they return or clone. `tests/native/c/build_and_run.sh` checks that no routine addresses below `sp`, and `tests_b.c` runs them under a timer's signals.

## Running it

`tests/native/run.sh` builds the object that the compiler would link, as a program, and runs it on AArch64 Linux. See its `README.md`. It needs no compiler of Rattle, since these `.rt` files are plain Rust once their attributes go.

`python3 -I tests/spec_lint.py` compares each routine of `src/` that has a fragment in `specs/` with it, instruction by instruction, and the numbers that the specs name with the constants of the Rust. Run it after a change to either. It needs no container.
