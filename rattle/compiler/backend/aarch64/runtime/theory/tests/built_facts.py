#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Tests on a running program what `../specs/Built.antt` says of the settings once `main` runs.

Usage, on AArch64 Linux: built_facts.py PROGRAM [clock | calls], a linked Rattle program whose `main` never
returns (with `calls`, any program, which it only reads: no translated call is linked, as
`has_call_plain` asks of what `has_call` claims); `clock` says that it reads the time (`std::time::Instant::now` in a loop, say). It stops the program with ptrace and reads `_settings`: the two
words of the table space (`HasSettings` of the tables), the default stack size at 16
(`has_default_size`), the clock at 24 (`has_clock_address`: `__kernel_clock_gettime` of the vDSO, if the program reads the time;
otherwise the start leaves there what `sysinfo` wrote) and the two
slots at 112 (`has_slots`, empty before a `spawn`).

Not tested: the thread pointer (`thread_pointer_offset`) and the thread locals' marks, which have no
symbols; `region_size`, which needs a program that spawns; the code (`tests/spec_lint.py`).
"""

import ctypes
import os
import re
import signal
import struct
import subprocess
import sys
import time


def symbols(data, kind=2):
    shoff, = struct.unpack_from("<Q", data, 40)
    size, count = struct.unpack_from("<HH", data, 58)
    headers = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * size) for i in range(count)]
    out = {}
    for h in headers:
        if h[1] == kind:  # SHT_SYMTAB, or SHT_DYNSYM 11
            names = headers[h[6]][4]
            for at in range(h[4], h[4] + h[5], 24):
                name, _, _, _, value, length = struct.unpack_from("<IBBHQQ", data, at)
                end = data.index(b"\0", names + name)
                out[data[names + name:end].decode()] = (value, length)
    return out


def main():
    path = os.path.realpath(sys.argv[1])
    table = symbols(open(path, "rb").read())
    with open(os.path.join(os.path.dirname(__file__), "../../specs/Calls.antt")) as calls:
        rows = re.findall(r'\("(\w+)", \d+, \d+, (\d+)\)', calls.read())
    translated = [name for name, form in rows if int(form) > 1 and "_" + name in table]
    if sys.argv[2:] == ["calls"]:
        print(("FAILS " if translated else "ok    ") + "no translated call is linked",
              " ".join(translated))
        sys.exit(1 if translated else 0)
    settings, length = table["_settings"]
    process = subprocess.Popen([path])
    failed = False

    def fact(name, holds, detail=""):
        nonlocal failed
        failed |= not holds
        print(("ok    " if holds else "FAILS ") + name + ("" if holds else ": " + detail))

    try:
        time.sleep(0.5)  # `main` never returns, and the start is long over
        with open(f"/proc/{process.pid}/maps") as maps:
            areas = [line.split() for line in maps]
        base = min(int(a[0].split("-")[0], 16) for a in areas if a[-1] == path)
        vdso = [int(x, 16) for a in areas if a[-1] == "[vdso]" for x in a[0].split("-")]
        with open(f"/proc/{process.pid}/mem", "rb", 0) as memory:
            memory.seek(base + settings)
            words = struct.unpack("<16Q", memory.read(128))
        address = base + settings
        overflow = base + table["_overflow"][0]
        fact("overflow % 4 = 0", overflow % 4 == 0, hex(overflow))
        fact("settings % 8 = 0", address % 8 == 0, hex(address))
        fact("the table space starts 128 bytes on", words[0] == address + 128, hex(words[0]))
        fact("its size is the rest of _settings", words[1] == length - 128,
             f"{words[1]} and {length - 128}")
        fact("the default stack size is positive and at most 2^48", 0 < words[2] <= 2**48,
             str(words[2]))
        if sys.argv[2:] == ["clock"]:
            with open(f"/proc/{process.pid}/mem", "rb", 0) as memory:
                memory.seek(vdso[0])
                library = memory.read(vdso[1] - vdso[0])
            wanted = vdso[0] + symbols(library, 11)["__kernel_clock_gettime"][0]
            fact("the clock is the vDSO's", words[3] == wanted, f"{words[3]:#x} and {wanted:#x}")
        fact("both slots are empty", words[14] == 0 and words[15] == 0, str(words[14:16]))
        print(f"      default stack size {words[2]}, word 3 {words[3]:#x}")
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
