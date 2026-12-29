# Registers and stack of each call on a Mac

A Rattle program on a Mac enters
[gate.s](../../rattle/compiler/backend/aarch64/macos/gate.s) for every system
call, and the gate runs C functions of the shim and of libSystem on a second
stack, the host stack. These checks make each supported call and record what it
does to the registers, to the program's stack and to the host stack. They are
finite measurements. **No proof covers these calls, and no depth here is a bound.**

```sh
python3 -B macos/frames/frames.py           # print the table
python3 -B macos/frames/test_frames.py -v   # check it and plant faults
```

This needs Apple Silicon and the Xcode command line tools. It needs no Rattle
compiler.

## What is measured

[guest.c](guest.c) has 171 cases for 91 of the 93 call numbers that the layer
answers, with errors among them. It enters the gate through the stub that
compiled programs have ([probe.s](probe.s)). Each case runs eight times on the
main thread and eight times on a thread that the layer starts. A round and the
next have opposite bits in every register and every painted byte.

| What | How |
| --- | --- |
| Registers | `x1` to `x15`, `x19` to `x30`, `sp`, the flags, all 128 bits of `v0` to `v31`, `fpcr` and `fpsr` are set before the call and compared after it |
| Stack arguments | 64 KiB from the program's `sp` upward are painted and compared |
| Below `sp` | 64 KiB below it are painted too, so anything that a call leaves there shows |
| What C keeps | A copy of the gate records `x19` to `x29`, `sp` and `d8` to `d15` right after each C function, before it restores anything |
| Host stack, written | The stack is painted below the place where C starts. The deepest changed byte gives the depth |
| Host stack, room | A forked copy repeats the call on a stack that ends at a page without access. The least room that still gives the right answer is found by bisection |

Every answer is compared too. The last argument of `openat`, `fcntl` and `ioctl`
goes to libSystem on the host stack, and its effect is checked: a file's mode, a
flag and a count.

## Results

[results.tsv](results.tsv) has every case, from an M2 Max with macOS 27.3 on
2026-12-28.

* **Registers and stack arguments:** all kept in all 171 cases, and nothing
  written below the program's `sp`. The C functions kept what the calling
  convention asks of them.
* **One difference:** a new thread starts with its parent's integer and vector
  registers and flags, but not with `fpcr` and `fpsr`, which Linux hands on too.
  The runtime's thread start reads only `x2`, `x4` and `x5`.
* **Host stack:** the deepest call used 5,632 bytes. The smallest stack here is
  that of a new thread, with 532,352 bytes for C.

| Most bytes seen | Calls |
| --- | --- |
| 0 | The six identity calls |
| Up to 128 | 21 calls, such as `pread`, `fsync`, `getrlimit` and `getrandom` |
| Up to 2,752 | 43 calls, such as `openat`, `read`, `write`, `futex` and most socket calls |
| Up to 3,312 | 20 calls: `getcwd`, `close`, `utimensat`, `dup`, `dup3`, `fcntl`, `pselect6`, `ppoll`, `signalfd4`, the three `epoll` calls, `clock_gettime`, `rt_sigprocmask`, `munmap`, `mremap`, `mmap`, `madvise`, `clone` and the Mac's own spawn |
| 5,632 | `getdents64` |

`epoll_pwait` holds 64 events of the kernel, 2,048 bytes, in the frame that all
calls but the simplest share. Before it was added most of them used 1,728
bytes less.

A failure often goes deeper than a success: `write` used 120 bytes for a file
and 2,640 for a pipe that nobody reads.

The two ways to measure the depth agree in 157 cases. In the other 14 they
differ by 48 to 592 bytes, in both directions. All 14 allocate or free memory
on the way, so the allocator's state is the likely reason. A second run gave
other depths in six cases, of `close`, `epoll_ctl`, `munmap`, `mremap` and
`mmap`, by up to 464 bytes. So take the larger number, and only as the most that
was seen.

## Planted faults

The test changes copies of the layer: a lost scratch register, kept register,
vector register, flag or rounding mode, a write under `sp` or to a stack
argument, a C function that loses `x23` and `d11`, and one that uses 40,000
bytes. Each showed in its own column. A function that reserves 40,000 bytes but
writes only near the top shows in the room alone.

## Not measured

* `exit` and `exit_group`, which don't come back.
* `x16` and `x17`, which a call may change, and `x18`, which macOS reserves.
* Other options and errors of these calls, a futex that another thread wakes,
  and signals that arrive during a call.
* A compiled Rattle program. The guest is C and assembly.
* macOS 15 and 26. The depths belong to one version of libSystem.
