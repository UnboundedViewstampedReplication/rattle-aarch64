# The translations of the runtime twin, as numbers and bytes

The runtime twin (`../../src`) makes some calls of x86-64 by calls of AArch64 that give another form: other open flags, a smaller `struct stat`, a padded `struct epoll_event`, a `struct semid64_ds` with fewer words, records of `getdents64`, times that `ppoll`, `pselect6` and `utimensat` take. This library says what each routine does to its data, as a function of numbers and bytes, with no machine in it. It is unit H2-0 of the AArch64 proofs: the statement that a routine, run on the A64 machine, gives exactly this comes with H2.

It needs the A64 model for `A64.Base` (`load`, bytes as a function from an address) and nothing else. From `rattle/`, after `cargo build --release -p antt` in `../antt`, `bootstrap/mounts/generate.sh` and `MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs bootstrap/mounts/generate.sh`:

    ANTT=$PWD/../antt/target/release/antt compiler/backend/aarch64/runtime/theory/translate/check.sh

| Module | What it says |
|---|---|
| `Flags` | The four open flags that are other bits on AArch64 (`O_DIRECT`, `O_LARGEFILE`, `O_DIRECTORY`, `O_NOFOLLOW`): turning them is an involution, each goes where AArch64 has it, no other bit moves, `O_TMPFILE` turns right. |
| `Moves` | A structure made from another by moves of bytes, and zero where no move reaches: `translate`. It reads only the bytes that the moves start in, and writes none past the end of the structure. |
| `Stat` | `struct stat`, 128 bytes to 144: each field, the zero padding, what is read and written. |
| `Semid` | `struct semid64_ds`, 88 bytes to 104, with the field order of the 6.18 headers. |
| `Epoll` | `struct epoll_event`: one event from the program's 12 bytes to Linux's 16 (`epoll_ctl`), and `n` events from Linux's 16 to the program's 12 (`epoll_wait`). |
| `Dents` | The record of `getdents` from that of `getdents64`: the name moves down by a byte and the type goes to the end. The buffer is a walk through the records. |
| `Times` | The timeout of `poll`, the timespec made from the timeval of `select` and back, what is left of it, the times of `utime`, `utimes` and `futimesat`. |

The layouts were checked against the 6.18 tag of the public Linux tree (fetched with `gh api repos/torvalds/linux/contents/PATH?ref=v6.18`): `arch/x86/include/uapi/asm/sembuf.h`, `arch/x86/include/uapi/asm/stat.h`, `include/uapi/asm-generic/{ipcbuf,sembuf,stat,posix_types}.h`, `include/uapi/linux/eventpoll.h`, `include/linux/dirent.h` and `fs/readdir.c`. What each gave:

- `struct stat`: x86-64 has 144 bytes and AArch64 (generic) 128, with the fields of `Stat.antt`.
- `struct semid64_ds`: 104 bytes on x86-64 (each time is followed by an unused word, then `sem_nsems` and two more) and 88 on AArch64, after the same `ipc64_perm` of 48 bytes.
- `struct epoll_event`: packed on x86-64 only (`EPOLL_PACKED`, `#ifdef __x86_64__`), so 12 bytes there and 16 elsewhere.
- `getdents`: `filldir` has `reclen = ALIGN(18 + namlen + 2, 8)` and puts the type at `reclen - 1`; `filldir64` has `ALIGN(19 + namlen + 1, 8)` and puts it at byte 18. The two sizes are equal.

`tests/run.sh` runs the routines and the spec on the same data: `collect.c` makes `fstat`, `semctl`, `epoll_wait` and `getdents` through Linux and through the routines, and `antt nf` runs the spec on what Linux gave. On 2026-12-21 it gave the same bytes for all four (144, 104, 36 and 136 of them). It runs on AArch64 Linux, and builds the routines with `../../tests/native/run.sh`.

Not here: that the routines do this, what a whole `getdents` buffer keeps past its records (that the records fit in the bytes that Linux gave), and the calls that are made with other operands only (`*at` forms): those are about registers and need the machine.
