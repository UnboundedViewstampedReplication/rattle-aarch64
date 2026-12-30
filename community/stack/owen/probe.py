#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run six instructions from Owen's report on a native ARM64 host."""
import ctypes
import platform
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from check import summary

HERE = Path(__file__).resolve().parent
Word = ctypes.c_uint64
LOCAL_WORDS = 464 // 8
PARAM_WORDS = 272 // 8
OPCODES = {
    "local23": 0xf9006be0,
    "local24": 0xf90067e0,
    "direct_store": 0xf81003a1,
    "temporary_store": 0xf81d83a2,
    "temporary_load": 0xf94077e3,
    "final_store": 0xf90007e3,
}


def compare(name, expected, actual):
    for i, wanted in enumerate(expected):
        if wanted != actual[i]:
            raise ValueError(f"{name}, sp+{8*i}: expected {wanted:016x}, got {actual[i]:016x}")


def run(lib, data, control=False):
    summary(data)  # Check the recording independently before using it as a reference.
    words = struct.unpack("<102Q", data)
    for name, wanted in OPCODES.items():
        got = ctypes.c_uint32.in_dll(lib, name).value
        if got != wanted:
            raise ValueError(f"{name}: expected instruction {wanted:08x}, got {got:08x}")

    for probe in (lib.probe_local, lib.probe_parameters):
        probe.argtypes = [ctypes.POINTER(Word), Word, Word]
    lib.probe_local.restype = None
    lib.probe_parameters.restype = Word

    marker, second = words[96:98]
    guard = 0xcafefeed00000000
    n = LOCAL_WORDS
    for start, local in ((0, 23), (48, 24)):
        expected = [guard + 48 + i for i in range(n)]
        # Local i is 72 + 8*i bytes below x29.
        for i in range(1, 49):
            expected[n - 9 - i] = guard + i
        frames = (Word * (2*n))(*expected)
        lib.probe_local(frames, marker, local)
        expected[n - 9 - local] = marker
        after = frames[n:]
        compare(f"local {local}", expected, after)
        if tuple(after[n - 9 - i] for i in range(1, 49)) != words[start:start+48]:
            raise ValueError(f"local {local}: differs from recorded output")
        opcode = OPCODES[f"local{local}"]
        if control:
            continue
        print(f"{opcode:08x}: local {local} at x29-{72+8*local} changed, "
              f"{n-1} other words intact")

    n = PARAM_WORDS
    expected = [guard + i for i in range(n)]
    frames = (Word * (5*n))(*expected)
    loaded = lib.probe_parameters(frames, marker, second)
    if loaded != second:
        raise ValueError(f"reload: expected {second:016x}, got {loaded:016x}")
    for step, (name, depth, value) in enumerate((
        ("direct_store", 256, marker),
        ("temporary_store", 40, second),
        ("temporary_load", None, None),
        ("final_store", 264, second),
    ), 1):
        if depth is not None:
            expected[n - depth//8] = value
        if control and step == 2:
            # sp+24 is intentionally zero only in this snapshot.
            try:
                compare(name, expected, frames[step*n:(step+1)*n])
            except ValueError as exc:
                if not str(exc).startswith("temporary_store, sp+24:"):
                    raise
                print("Caught the temporary overwrite:", exc)
            else:
                raise ValueError("missed the temporary overwrite")
            changed = expected.copy()
            changed[3] = 0
            compare(name, changed, frames[step*n:(step+1)*n])
            continue
        compare(name, expected, frames[step*n:(step+1)*n])
        if control:
            continue
        change = f"x29-{depth} changed" if depth else f"x3={loaded:016x}, frame unchanged"
        print(f"{OPCODES[name]:08x}: {change}, {n}/{n} words matched")


if __name__ == "__main__":
    if platform.machine().lower() not in ("arm64", "aarch64") or sys.byteorder != "little":
        sys.exit("Requires little endian ARM64")
    try:
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "probe.so"
            subprocess.run(["cc", "-shared", str(HERE / "probe.S"), "-o", str(out)], check=True)
            data = (HERE / "words.bin").read_bytes()
            run(ctypes.CDLL(str(out)), data)
            changed = Path(work) / "control.so"
            subprocess.run(["cc", "-shared", "-DTRANSIENT_CONTROL", str(HERE / "probe.S"),
                            "-o", str(changed)], check=True)
            run(ctypes.CDLL(str(changed)), data, control=True)
            print("PASS both final frames match the same 34 words")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"FAIL: {error}")
