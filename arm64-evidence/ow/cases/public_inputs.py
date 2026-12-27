#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Optional adapter for a pinned, data-only export of the public comparison vectors."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

sys.path.insert(0, str(Path("rattle/compiler/backend/aarch64/model/tests/vectors").resolve()))
import classes

INPUT_SHA256 = "466c62546eec15b2c9dd2295e82e35668464a315a61d9b5dd7284422ecad1ce7"


def memory(asm, registers, sp):
    # All measured memory operands are naturally aligned. Only the addressed
    # 256-byte block could be read or changed by one of these instructions.
    base, delta = re.search(r"\[(sp|x\d+)(?:, #(-?\d+))?\]", asm).groups()
    base_addr = sp if base == "sp" else registers[int(base[1:])]
    address = base_addr + int(delta or 0)
    start = address & -256
    if not 0x10000000 <= start < 0x10008000:
        raise ValueError("unexpected address")
    index = (start - 0x10000000) // 256
    data = bytes((37 * j + 11 * index + 5) & 255 for j in range(256))
    return f"{start:x}:" + data.hex()


def encode(out, exported):
    raw = exported.read_bytes()
    if hashlib.sha256(raw).hexdigest() != INPUT_SHA256:
        raise ValueError("expected the pinned 6,458-case JSONL export")
    print("case_data_sha256", INPUT_SHA256)
    vectors = list(map(json.loads, raw.splitlines()))
    groups = {}
    ops = []
    windows = Counter()
    for i, (asm, registers, sp, flags) in enumerate(vectors):
        # The comparison harness places local labels two instructions
        # forward and backward. The recorder uses one instruction per slot.
        asm = re.sub(r"\b1f$", ".+8", asm)
        asm = re.sub(r"\b2b$", ".-8", asm)
        group = "integer"
        if asm.startswith("f"):
            group = "float"
        elif asm.startswith(("b", "cb", "cset")):
            group = "control"
        elif asm.startswith("dmb"):
            group = "atomic"
        mem = "-"
        if "[" in asm:
            mem = memory(asm, registers, sp)
            windows[mem.split(":")[0]] += 1
            group = "atomic" if asm.startswith(("casal", "swpal", "ldaddal")) else "memory"
        x = dict(enumerate(registers))
        x[30] = 1
        v = dict(enumerate(reversed(registers)))
        state = classes.Case("PublicCase", asm, x=x, v=v, nzcv=flags, sp=sp).state()
        ops.append(asm)
        groups.setdefault(group, []).append((i, asm, state, mem))
    print("windows", len(windows), "inputs", {k: len(v) for k, v in groups.items()})
    out.mkdir()
    (out / "words.s").write_text(".arch armv8.3-a\n.text\n" + "\n".join(ops) + "\n")
    subprocess.run(["as", out / "words.s", "-o", out / "words.o"], check=True)
    subprocess.run(["objcopy", "-O", "binary", "-j", ".text", out / "words.o",
                    out / "words.bin"], check=True)
    code = (out / "words.bin").read_bytes()
    if len(code) != len(ops) * 4:
        raise ValueError("expected one word per instruction")
    for group, rows in groups.items():
        with (out / f"{group}.cases").open("w") as stream:
            for i, asm, state, mem in rows:
                word = struct.unpack_from("<I", code, 4*i)[0]
                print(f"{group}-{i:05d}", group, asm.split()[0], asm, f"{word:08x}",
                      state, mem, "ok", file=stream, sep="\t")


if __name__ == "__main__":
    encode(Path(sys.argv[1]), Path(sys.argv[2]))
