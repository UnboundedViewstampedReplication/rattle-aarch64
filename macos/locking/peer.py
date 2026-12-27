#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Obey the same commands as guest.rs with the host's own system calls. The errors have Linux's numbers."""
import errno
import fcntl
import os
import sys

LINUX = {errno.ENOENT: 2, errno.EEXIST: 17, errno.ENOTDIR: 20, errno.ELOOP: 40}
LETTERS = {"t": os.O_TRUNC, "c": os.O_CREAT, "x": os.O_CREAT | os.O_EXCL, "n": os.O_NOFOLLOW, "d": os.O_DIRECTORY}
LOCKS = {"lock": fcntl.LOCK_EX, "share": fcntl.LOCK_SH, "unlock": fcntl.LOCK_UN,
         "try": fcntl.LOCK_EX | fcntl.LOCK_NB, "try-share": fcntl.LOCK_SH | fcntl.LOCK_NB}
COPIES = 512


def record(number):
    return b"%08d\n" % number * COPIES


def number(data):
    found = int(data[:8] or b"0")
    if data != record(found):
        raise ValueError("a mixed record")
    return found


def device(number):
    """Linux's form of a device number, which the runtime gives a guest on a Mac too."""
    major, minor = os.major(number), os.minor(number)
    return (major & 0xfff) << 8 | minor & 0xff | (minor >> 8) << 20 | (major >> 12) << 44


def opened(path, how):
    flags = os.O_RDWR if "r" in how and "w" in how else os.O_WRONLY if "w" in how else os.O_RDONLY
    for letter, flag in LETTERS.items():
        flags |= flag if letter in how else 0
    return os.open(path, flags, 0o666)


def lock(fd, how):
    try:
        fcntl.flock(fd, LOCKS[how])
    except BlockingIOError:
        return "busy"
    return "ok"


def race(fd, rounds, locking, update, draft):
    busy = 0
    for _ in range(int(rounds)):
        if locking != "none":
            while lock(fd, "lock" if locking == "wait" else "try") == "busy":
                busy += 1
        if update == "replace":
            with open("state", "rb") as f:
                following = number(f.read()) + 1
            with open(draft, "wb") as f:
                f.write(record(following))
            os.rename(draft, "state")
        else:
            os.pwrite(fd, record(number(os.pread(fd, 1 << 16, 0)) + 1), 0)
        if locking != "none":
            lock(fd, "unlock")
    return f"ok {busy}"


def obey(files, name, *words):
    if name == "rename":
        os.rename(*words)
        return "ok"
    slot, words = int(words[0]), words[1:]
    if name in ("open", "close") and slot in files:
        os.close(files.pop(slot))
    if name == "open":
        files[slot] = opened(words[1], words[0])
    elif name in LOCKS:
        return lock(files[slot], name)
    elif name == "id":
        status = os.fstat(files[slot])
        return f"ok {device(status.st_dev)}:{status.st_ino}"
    elif name == "read":
        return "ok " + os.pread(files[slot], 1 << 16, 0).decode()
    elif name == "write":
        os.ftruncate(files[slot], 0)
        os.pwrite(files[slot], words[0].encode(), 0)
    elif name == "race":
        return race(files[slot], *words)
    return "ok"


def main():
    files = {}
    for line in sys.stdin:
        try:
            reply = obey(files, *line.split())
        except OSError as error:
            reply = f"error {LINUX[error.errno]}"
        except ValueError:
            reply = "error InvalidData"
        print(reply, flush=True)


if __name__ == "__main__":
    main()
