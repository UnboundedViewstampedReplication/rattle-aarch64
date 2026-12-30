#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Show each difference from Linux seen on a Mac with a small program, and say when it is expected.

A case has a small program, what it should give on Linux, what a Mac gives, and a predicate that
asks the running system whether that is expected here. The run fails when an expected difference
no longer happens, and when a program differs and no predicate explains it.
"""
import argparse
import ctypes
import errno
import hashlib
import mmap
import os
from pathlib import Path
import platform
import socket
import subprocess
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

HERE = Path(__file__).resolve().parent
# `bin/rattle-host` of the published 0.3.2 kit, which names no version of its own.
KIT_0_3_2 = "0a416750014e169ecde5270f6138c363ff739d710b13c27dc1f6beba2c0e5236"


def darwin():
    return platform.system() == "Darwin"


def kit_0_3_2(kit, _):
    return darwin() and hashlib.sha256((kit / "bin/rattle-host").read_bytes()).hexdigest() == KIT_0_3_2


def refuses_bytes(_, work):
    """APFS takes no name that isn't UTF-8."""
    try:
        os.close(os.open(os.fsencode(work) + b"/\xfe", os.O_CREAT, 0o600))
    except OSError as error:
        return darwin() and error.errno == errno.EILSEQ
    return False


def wants_an_interface(*_):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.bind(("127.0.0.1", 0))
        try:
            sender.sendto(b"\1", ("224.0.0.251", 9))
        except OSError as error:
            return darwin() and error.errno == errno.EADDRNOTAVAIL
    return False


def empties_at_once(kit, _):
    """Kits after 0.3.2 wait or answer WouldBlock as on Linux."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.setblocking(False)
        try:
            receiver.recv(0)
        except BlockingIOError:
            return False
    return kit_0_3_2(kit, _)


def null_device():
    """The number of /dev/null here, packed as Linux packs one."""
    number = os.stat("/dev/null").st_rdev
    return os.major(number) << 8 | os.minor(number)


def other_null(*_):
    return darwin() and null_device() != 259


def maps_upwards(*_):
    """Linux puts a new mapping below the last one, and the heap's blocks then lie side by side."""
    libc = ctypes.CDLL(None)
    libc.mmap.restype = ctypes.c_void_p
    libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    size = 1 << 19
    made = [libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_PRIVATE | mmap.MAP_ANON, -1, 0) for _ in range(8)]
    libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    for at in made:
        libc.munmap(at, size)
    return darwin() and made[-1] > made[0]


def cases():
    """name: (program, builder and its flags, on Linux, on a Mac, when the Mac's is expected).

    A result is (exit status, stdout, a line of stderr), or ("refused", the compiler's error)."""
    ran = lambda text: (0, text + "\n", "")
    null = str(null_device())
    return {
        "chown": ("chown", ("rattle-mac",), ran("true true"),
                  (125, "", "shim: Linux system call 54 is not answered yet"), kit_0_3_2),
        "name": ("name", ("rattle-mac",), ran("made"), ran("Some(84)"), refuses_bytes),
        "multicast": ("multicast", ("rattle-mac",), ran("true"), ran("false"), wants_an_interface),
        "empty": ("empty", ("rattle-mac",), ran("WouldBlock"), ran("received 0"), empties_at_once),
        "device": ("device", ("rattle-mac", "--quick"), ran("259"), ran(null), other_null),
        "dense": ("dense", ("rattle-mac",), ran("true"), ran("false"), maps_upwards),
        "stubs": ("device", ("rattle-baseline",), ran(null),
                  ("refused", "no room for the stubs after the code"), kit_0_3_2),
        "gate": ("device", ("rattle-mac",), ran(null), ("refused", "no room for gate stubs"), kit_0_3_2),
    }


def observe(kit, source, builder, expected, work):
    """Build and run one program. A line of stderr counts only where one is expected."""
    program = work / "program"
    built = subprocess.run([kit / "bin" / builder[0], *builder[1:], source, "-o", program,
                            *(unproved.words(kit) if builder[0] == "rattle-mac" else ())],
                           capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    if built.returncode:
        for result in expected:
            if result[0] == "refused" and result[1] in built.stderr:
                return result
        return "refused", built.stderr.strip()[-2000:]
    done = subprocess.run([program], cwd=work, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL)
    lines = done.stderr.splitlines()
    wanted = next((r[2] for r in expected if len(r) == 3 and r[2] in lines), None)
    return done.returncode, done.stdout, wanted if wanted is not None else done.stderr


def judge(got, linux, mac, expected):
    if got == mac and expected:
        return True, "differs, as expected here"
    if got == linux:
        return (False, "FAIL: the exception no longer happens") if expected else (True, "same as Linux")
    return False, f"FAIL: unexplained difference: {got!r}"


def check(kit, name, case, source=None, predicate=None):
    program, builder, linux, mac, expected = case
    with tempfile.TemporaryDirectory(prefix="rattle-mismatch-") as folder:
        work = Path(folder)
        source = source or HERE / f"{program}.rt"
        holds = (predicate or expected)(kit, work)
        fine, said = judge(observe(kit, source, builder, (linux, mac), work), linux, mac, holds)
    print(f"{name}: {said}", flush=True)
    return fine, said


def control(kit):
    """Each of the two failures once."""
    with tempfile.TemporaryDirectory(prefix="rattle-mismatch-") as folder:
        valid = Path(folder) / "name.rt"
        text = (HERE / "name.rt").read_text()
        if text.count(r"\xff") != 1:
            raise ValueError("the control's text is gone")
        valid.write_text(text.replace(r"\xff", "a"))
        passes = check(kit, "control, a name that is UTF-8", cases()["name"], source=valid)
    unexplained = check(kit, "control, no predicate holds", cases()["device"], predicate=lambda *_: False)
    if "no longer happens" not in passes[1] or "unexplained" not in unexplained[1]:
        raise SystemExit("a control was not refused")
    print("PASS: both controls fail as they should")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="an installed Mac kit")
    parser.add_argument("--control", action="store_true", help="show that both kinds of failure are found")
    args = parser.parse_args()
    kit = args.kit.resolve(strict=True)
    if args.control:
        return control(kit)
    fine = [check(kit, name, case)[0] for name, case in cases().items()]
    print(f"{sum(fine)} of {len(fine)} as expected")
    raise SystemExit(not all(fine))


if __name__ == "__main__":
    main()
