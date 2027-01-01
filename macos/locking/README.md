# Check file locks between two processes

Two compiled processes open, lock, rename and rewrite the same files, on
Apple Silicon and on ARM64 Linux. It is a finite test. **No proof covers
these executables.**

```sh
python3 -B macos/locking/build.py /path/to/rattle-host "$PWD/lock-programs"
python3 -B macos/locking/check.py lock-programs/macos/*
```

`build.py` needs Apple Silicon, the Xcode command line tools and a trusted
hosted compiler, such as `rattle-host` from the
[developer package](../package/dev/README.md). It builds [guest.rs](guest.rs)
for both systems with each of the three code generators. Copy
`lock-programs/linux` and this checkout to an ARM64 Linux machine or
container with Python 3.9 or later, and run

```sh
python3 -B macos/locking/check.py lock-programs/linux/*
```

[Our results](results.json) are from macOS 27.3 on an M2 Max, and from Linux
7.0 in a container on that Mac, on overlayfs and on tmpfs. Every program
passed on both systems.

## What it checks

`check.py` sends commands to the two processes in a fixed order, and compares
each answer. It then reads the folder itself and expects exactly the files and
contents named here. Each scenario runs with two compiled processes, and with
a compiled one beside [peer.py](peer.py), which makes the host's own calls
from Python, in either order.

| Scenario | What has to hold |
| --- | --- |
| Contention | `try_lock` and `try_lock_shared` say `WouldBlock` at once while the other process has the lock, and succeed after `unlock`. Shared locks admit each other. A second open file in the same process is kept out too. |
| Waiting | `lock` and `lock_shared` give no answer until the other process unlocks. |
| Release | Closing the file ends its lock. So does the end of the process, by itself or by `SIGKILL`. |
| Renaming | The lock and the inode stay with the file under its new name, and after another file replaces it. A new file at the old name has a lock of its own. |
| Links | `O_NOFOLLOW` gives error 40, Linux's `ELOOP`, for a link to a file, to a folder or to nothing. With `O_CREAT` or `O_TRUNC` it changes nothing. A link earlier in the path is followed. |
| Updates | Both processes add one to a 4,608-byte record 1,000 times each. Under `lock` or `try_lock` none of the 2,000 updates is lost, in place or by renaming a draft over the record. A reader never sees part of a record or an older one while drafts replace it. |

Under `try_lock` a race counts only if a process found the lock taken. In 8 of
288 races in place, one process ended before the other began, so the check
repeats such a race, up to 20 times. The same race without a lock has to lose
updates, or the check fails.

## Where the systems differ

`flock` does not promise what is left of a shared lock after an attempt to make
it exclusive fails. Linux drops the shared lock and macOS keeps it. A program
that relies on either behaves differently on the other system. The check
records this and does not judge it.

## Test the check

```sh
python3 -B macos/locking/test_check.py -v
```

It runs the check on the host's own calls, and expects it to find each of 14
planted faults, such as a lock that belongs to the process, an error number
that was not translated and an update without a lock. It needs no Rattle
compiler. On x86-64 Linux with rustc it also builds `guest.rs` with Rust's
own library and checks that.
