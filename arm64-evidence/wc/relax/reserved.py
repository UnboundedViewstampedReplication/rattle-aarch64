#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Checks the program's code of a Mac executable that Rattle built against the registers that the
Mac ABI reserves and that a function has to keep. It reads the disassembly of the __RTEXT segment,
which has the compiled code, the runtime's routines and the stubs of system calls.

  reserved.py EXECUTABLE              check
  reserved.py --controls EXECUTABLE   check, then check that three patched copies are refused

It is a scan of one executable's instructions, not a proof. libSystem, the C and assembly runtime in
__TEXT and foreign objects are outside it."""
import os
import re
import struct
import subprocess
import sys
import tempfile

SAVED = {19, 20, 21, 27, 28}  # what a Rattle function keeps, beside x29 and sp
NO_DESTINATION = re.compile(r"(st[a-z]*|cmp|cmn|tst|ccmp|b|b\..*|bl|blr|br|ret|cbz|cbnz|tbz|tbnz|"
                            r"udf|dmb|dsb|isb|nop|yield|svc|brk|msr|prfm|fcmp)$")


def disassemble(path):
    out = subprocess.run(["otool", "-V", "-s", "__RTEXT", "__text", path], check=True,
                         capture_output=True, text=True).stdout
    code = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-f]{16}", parts[0]):
            operands = parts[2].split(";")[0].strip() if len(parts) > 2 else ""
            code.append((int(parts[0], 16), parts[1], operands))
    if not code:
        sys.exit("error: no __RTEXT,__text in " + path)
    return code


def registers(text):
    return [int(n) for n in re.findall(r"\b[xw](\d+)\b", text)]


def written(op, operands):
    """The general registers that the instruction writes."""
    out = []
    base = re.search(r"\[(x\d+)(?:, [^\]]*)?\]!|\[(x\d+)\], ", operands)
    if base:
        out += registers(base.group(1) or base.group(2))
    if op.startswith(("stx", "stlx", "cas", "swp", "ldadd", "ldclr", "ldset", "ldeor")):
        out += registers(operands.split("[")[0])
    elif not NO_DESTINATION.match(op) and op != ".long":
        first = operands.split(",")
        out += registers(first[0])
        if op.startswith(("ldp", "ldaxp", "ldxp")):
            out += registers(first[1])
    return out


def problems(code):
    found = []
    saved, functions = set(), 0
    inside = False
    for index, (address, op, operands) in enumerate(code):
        line = f"{address:#x}: {op} {operands}"
        if 18 in registers(operands):
            found.append("x18 is named: " + line)
        step = re.match(r"sp, sp, #(-?0x[0-9a-f]+|-?\d+)(?:, lsl #12)?$", operands)
        pair = re.search(r"\[sp(?:, #(-?\w+))?\]!|\[sp\], #(-?\w+)", operands)
        for moved in ([step.group(1)] if op in ("add", "sub") and step else []) + (
                [pair.group(1) or pair.group(2)] if pair else []):
            if int(moved, 0) % 16:
                found.append("sp moves by no multiple of 16: " + line)
        # A function begins with `stp x29, x30, [sp, #-16]!; mov x29, sp` and ends before the next
        # one, or before the `udf` words that stand between the code and the runtime's routines.
        if (op, operands) == ("stp", "x29, x30, [sp, #-0x10]!") and index + 1 < len(code) \
                and code[index + 1][1:] == ("mov", "x29, sp"):
            inside, saved, functions = True, set(), functions + 1
        elif op in ("udf", ".long"):
            inside = False
        if inside and op.startswith("st"):
            saved.update(registers(operands.split("[")[0]))
        if inside:
            for register in set(written(op, operands)) & SAVED - saved:
                found.append(f"x{register} is written and was not saved: {line}")
    if not functions:
        found.append("no function found")
    return found, functions


def check(path):
    code = disassemble(path)
    found, functions = problems(code)
    return code, found, functions


def patched(path, data, code, address, word):
    """A copy of the executable with the word at `address` of __RTEXT changed."""
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19 and data[at + 8:at + 24].rstrip(b"\0") == b"__RTEXT":
            start, _, offset = struct.unpack_from("<QQQ", data, at + 24)
            out = bytearray(data)
            struct.pack_into("<I", out, address - start + offset, word)
            with open(path, "wb") as f:
                f.write(out)
            return
        at += size
    sys.exit("error: no __RTEXT segment")


def main():
    controls = sys.argv[1:2] == ["--controls"]
    path = sys.argv[-1]
    code, found, functions = check(path)
    if found:
        sys.exit("\n".join(found[:10]))
    print(f"{len(code)} words, {functions} functions: x18 is never named, sp moves in multiples of "
          "16, and no function writes a register that it keeps before saving it")
    if not controls:
        return
    with open(path, "rb") as f:
        data = f.read()
    first = next(i for i, c in enumerate(code) if c[1:] == ("mov", "x29, sp"))
    body = code[first + 1][0]
    with tempfile.TemporaryDirectory() as folder:
        for name, word, expected in [
                ("mov x18, x6", 0xAA0603F2, "x18 is named"),
                ("sub sp, sp, #8", 0xD10023FF, "sp moves by no multiple of 16"),
                ("mov x19, x6", 0xAA0603F3, "x19 is written and was not saved")]:
            copy = os.path.join(folder, "patched")
            patched(copy, data, code, body, word)
            found = check(copy)[1]
            if not any(line.startswith(expected) for line in found):
                sys.exit(f"error: accepted {name}")
            print(f"refused ({expected}): a function with `{name}`")


if __name__ == "__main__":
    main()
