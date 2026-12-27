# SPDX-License-Identifier: Apache-2.0
"""Fifteen failures in Rattle and in C: the same error under Linux's number, and its kind."""

import subprocess

import common

HERE = common.ROOT / "macos/observe"

# What each call has to fail with: Darwin's name of the error.
CASES = {
    "open_missing": "ENOENT", "open_through_file": "ENOTDIR",
    "open_directory_to_write": "EISDIR", "create_new_existing": "EEXIST",
    "mkdir_existing": "EEXIST", "rmdir_not_empty": "ENOTEMPTY",
    "name_too_long": "ENAMETOOLONG", "link_loop": "ELOOP", "udp_receive_empty": "EAGAIN",
    "accept_nobody": "EAGAIN", "tcp_read_empty": "EAGAIN", "pipe_read_at": "ESPIPE",
    "pipe_write_at": "ESPIPE", "bind_port_in_use": "EADDRINUSE",
    "connect_refused": "ECONNREFUSED",
}

# The number that Linux gives the same error, which a Rattle program has to see, and the kind that
# the library has to give it. The library has no kind for ELOOP outside itself.
LINUX = {
    "ENOENT": (2, "NotFound"), "ENOTDIR": (20, "NotADirectory"), "EISDIR": (21, "IsADirectory"),
    "EEXIST": (17, "AlreadyExists"), "ENOTEMPTY": (39, "DirectoryNotEmpty"),
    "ENAMETOOLONG": (36, "InvalidFilename"), "ELOOP": (40, "Uncategorized"),
    "EAGAIN": (11, "WouldBlock"), "ESPIPE": (29, "NotSeekable"),
    "EADDRINUSE": (98, "AddrInUse"), "ECONNREFUSED": (111, "ConnectionRefused"),
}


def lines(program, folder):
    folder.mkdir()
    done = subprocess.run([program], cwd=folder, capture_output=True, text=True, timeout=60)
    common.need(done.returncode == 0, f"{program.name} ended with {done.returncode}: {done.stderr}")
    found = {}
    for line in done.stdout.splitlines():
        name, *rest = line.split()
        if name in CASES:
            found[name] = rest
    return found


def differences(rattle, c):
    """The cases where either program failed otherwise than it has to."""
    wrong = []
    for name, error in CASES.items():
        number, kind = LINUX[error]
        if c.get(name, [None, None])[-1] != error:
            wrong.append(f"{name}: C gave {c.get(name)}, not {error}")
        elif rattle.get(name) != [str(number), kind]:
            wrong.append(f"{name}: Rattle gave {rattle.get(name)}, not {number} {kind}")
    return wrong


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        rattle = common.build(prefix, HERE / "errors.rt", folder / "rattle")
        common.run("xcrun", "clang", "-Wall", HERE / "errors.c", "-o", folder / "c")
        common.run("xcrun", "clang", "-Wall", "-DPLANT", HERE / "errors.c", "-o", folder / "planted")
        ours = lines(rattle, folder / "in-rattle")
        theirs = lines(folder / "c", folder / "in-c")
        for name in CASES:
            c, r = theirs.get(name, ["-"]), ours.get(name, ["-"])
            print(f"{name}: C {' '.join(c)}, Rattle {' '.join(r)}")
        wrong = differences(ours, theirs)
        common.need(not wrong, "; ".join(wrong))
        other = sum(int(theirs[name][0]) != LINUX[error][0] for name, error in CASES.items())
        print(f"{len(CASES)} failures agree, {other} of them under another number than Darwin's")

        wrong = differences(ours, lines(folder / "planted", folder / "in-planted"))
        common.need(len(wrong) == 1 and wrong[0].startswith("open_missing"),
                    f"the planted failure was not refused: {wrong}")
        print(f"control: refused, {wrong[0]}")
