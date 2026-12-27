#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Start a static AArch64 Linux program and record its state before its first instruction.

    capture.py PROGRAM OUT.json

The path, arguments, environment, limits and signal state are fixed below. ptrace stops the program at
the end of `execve`, so nothing of it has run. It is then killed. Everything recorded is read from the
kernel: registers by PTRACE_GETREGSET, memory by /proc/PID/mem, and pages by /proc/PID/maps.
"""
import ctypes
import json
import os
import platform
import resource
import signal
import sys

PATH = b"./launched"
ARGS = [b"cat", b"", b"-", b"two words", bytes(range(1, 256))]
ENV = [b"A=1", b"EMPTY=", b"no-equals-sign", b"UTF=\xce\xba\xff"]
STACK_LIMIT = 8 << 20
FILE_LIMIT = 1024

TRACEME, SETOPTIONS, GETREGSET = 0, 0x4200, 0x4204
EXITKILL = 0x100000
PRSTATUS, PRFPREG, ARM_TLS = 1, 2, 0x401
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.restype = ctypes.c_long
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


class Iovec(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("size", ctypes.c_size_t)]


def ptrace(request, pid, address=0, data=None):
    if libc.ptrace(request, pid, address, data) < 0:
        raise OSError(ctypes.get_errno(), "ptrace request %#x" % request)


def registers(pid, kind, size):
    buffer = ctypes.create_string_buffer(size)
    iov = Iovec(ctypes.addressof(buffer), size)
    ptrace(GETREGSET, pid, kind, ctypes.byref(iov))
    if iov.size < size:
        raise SystemExit("register set %#x is short" % kind)
    return buffer.raw


def vector(items):
    return (ctypes.c_char_p * (len(items) + 1))(*items, None)


def child():
    """Runs after fork: the signal state and the limits that the launch fixes, then `execve`."""
    for number in signal.valid_signals() - {signal.SIGKILL, signal.SIGSTOP}:
        signal.signal(number, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_SETMASK, [])
    for limit, soft in (resource.RLIMIT_STACK, STACK_LIMIT), (resource.RLIMIT_NOFILE, FILE_LIMIT):
        resource.setrlimit(limit, (soft, resource.getrlimit(limit)[1]))
    os.closerange(3, FILE_LIMIT)
    ptrace(TRACEME, 0)
    libc.execve(PATH, vector(ARGS), vector(ENV))


def number(text, key):
    return int(next(l for l in text.splitlines() if l.startswith(key + ":")).split()[1], 16)


def main():
    program, out = map(os.path.abspath, sys.argv[1:])
    if platform.machine() != "aarch64" or os.sysconf("SC_PAGESIZE") != 4096:
        raise SystemExit("run this on AArch64 Linux with 4 KiB pages")
    room = os.path.dirname(out)
    os.chdir(room)
    if not os.path.lexists(PATH):
        os.symlink(program, PATH)
    if os.path.realpath(PATH.decode()) != os.path.realpath(program):
        raise SystemExit("%s names another program" % PATH.decode())

    pid = os.fork()
    if pid == 0:
        try:
            child()
        finally:
            os._exit(127)
    _, status = os.waitpid(pid, 0)
    if not os.WIFSTOPPED(status) or os.WSTOPSIG(status) != signal.SIGTRAP:
        raise SystemExit("the program did not stop after execve: status %#x" % status)
    try:
        ptrace(SETOPTIONS, pid, 0, EXITKILL)
        proc = "/proc/%d/" % pid
        read = lambda name: open(proc + name, "rb").read()
        general = registers(pid, PRSTATUS, 34 * 8)
        floats = registers(pid, PRFPREG, 32 * 16 + 8)
        words = [int.from_bytes(general[i:i + 8], "little") for i in range(0, 34 * 8, 8)]
        pages = []
        for line in read("maps").decode().splitlines():
            span, rights, offset, _, _, *name = line.split(None, 5)
            low, high = (int(x, 16) for x in span.split("-"))
            pages.append({"low": low, "high": high, "rights": rights, "offset": int(offset, 16),
                          "name": name[0] if name else ""})
        memory = {}
        with open(proc + "mem", "rb", 0) as mem:
            for page in pages:
                if page["name"] in ("[vvar]", "[vvar_vclock]"):
                    continue  # The kernel's clock data. A process may read it, ptrace may not.
                mem.seek(page["low"])
                data = b""
                while len(data) < page["high"] - page["low"]:
                    data += mem.read(page["high"] - page["low"] - len(data)) or sys.exit("short read")
                memory["%x" % page["low"]] = data.hex()
        text = read("status").decode()
        stat = read("stat").decode().rsplit(")", 1)[1].split()
        record = {
            "kernel": platform.release(),
            "path": PATH.hex(), "args": [x.hex() for x in ARGS], "env": [x.hex() for x in ENV],
            "stack_limit": resource.prlimit(pid, resource.RLIMIT_STACK)[0],
            "pid": pid, "threads": len(os.listdir(proc + "task")),
            "blocked": number(text, "SigBlk"), "ignored": number(text, "SigIgn"),
            "seccomp": number(text, "Seccomp"),
            "personality": int(read("personality"), 16),
            "descriptors": sorted(map(int, os.listdir(proc + "fd"))),
            "x": words[:31], "sp": words[31], "pc": words[32], "pstate": words[33],
            "v": [int.from_bytes(floats[i:i + 16], "little") for i in range(0, 512, 16)],
            "fpsr": int.from_bytes(floats[512:516], "little"),
            "fpcr": int.from_bytes(floats[516:520], "little"),
            "tpidr": int.from_bytes(registers(pid, ARM_TLS, 8), "little"),
            "brk": int(stat[44]), "auxv": read("auxv").hex(),
            "maps": pages, "memory": memory,
        }
    finally:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    with open(out, "w", encoding="ascii") as f:
        json.dump(record, f, indent=1)
        f.write("\n")


main()
