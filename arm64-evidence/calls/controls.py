#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that the proof refuses altered calls, a smaller stack and another result.

usage: controls.py ANTT [ELF]    with the ELF, also run each altered program on this machine
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TEXT = (HERE / "src/Text.antt").read_text()
AT = {name: int(value, 16) for name, value in re.findall(r"^(\w+) = (0x[0-9a-f]+)$", TEXT, re.M)}


def bl(site, target):
    return 0x94000000 | ((target - site) // 4 & 0x3FFFFFF)


def text(site, old, new):
    """Text.antt with the `bl` at this site going to another address."""
    before, after = (f"{bl(AT[site], where):#010x}" for where in (old, new))
    if TEXT.count(before) != 1:
        raise SystemExit(f"{before} is not once in Text.antt")
    return "Text.antt", TEXT.replace(before, after)


def statement(old, new):
    whole = (HERE / "src/Statement.antt").read_text()
    if whole.count(old) != 1:
        raise SystemExit(f"{old!r} is not once in Statement.antt")
    return "Statement.antt", whole.replace(old, new)


# What is altered, the declarations of Bill.antt that have to be refused, and the `bl` to alter in the ELF.
CALLS = {
    "main calls discount for bill": ("call_site", "bill_at", AT["discount_at"], "main_calls_bill"),
    "bill calls excess for discount": ("bill_call", "discount_at", AT["excess_at"], "bill_calls_discount"),
    "discount calls smaller for excess": ("discount_call", "excess_at", AT["smaller_at"], "discount_calls_excess"),
    "excess calls smaller's second instruction": ("excess_call", "smaller_at", AT["smaller_at"] + 4, "excess_calls_smaller"),
}
CONTROLS = {"nothing": (None, set(), None)}
for name, (site, old, new, theorem) in CALLS.items():
    CONTROLS[name] = (text(site, AT[old], new), {theorem}, (AT[site], new))
CONTROLS["528 bytes of stack for 544"] = (statement("room = 544", "room = 528"), set(), None)
CONTROLS["a third off for a half"] = (statement("excess used included / 2", "excess used included / 3"), set(), None)


def check(antt, name):
    edit, theorems, _ = CONTROLS[name]
    # The project's mounts are relative, so a copy stands beside it.
    with tempfile.TemporaryDirectory(prefix="calls-control-", dir=HERE.parent) as folder:
        shutil.copytree(HERE / "src", Path(folder) / "src")
        shutil.copy(HERE / "antt-project.json", folder)
        if edit:
            (Path(folder) / "src" / edit[0]).write_text(edit[1])
        run = subprocess.run([antt, "check", "src/Bill.antt"], cwd=folder, capture_output=True, text=True, timeout=300)
    out = run.stdout + run.stderr
    summary = re.search(r"^src/Bill\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected", out, re.M)
    if not summary:
        raise SystemExit(f"{name}: no summary\n{out[-2000:]}")
    refused = set(re.findall(r"^src/Bill\.antt:\d+:\d+: (?:Type|Expected|Depends|Rewrite|No|Tactic)\w+: in `(\w+)`", out, re.M))
    for names in re.findall(r"^src/Bill\.antt:\d+:\d+: DependsOnUnadmitted: .*: ([\w, ]+)$", out, re.M):
        refused |= set(names.split(", "))
    main = {"from_there", "nested_calls"} & refused
    good = (run.returncode == 0 and not refused) if not edit else (run.returncode != 0 and main and theorems <= refused)
    return good, f"{name}: {summary[1]} admitted, {summary[2]} refused" + (f" ({', '.join(sorted(refused))})" if refused else "")


def execute(elf, name):
    alter = CONTROLS[name][2]
    data = bytearray(elf)
    if alter:
        site, target = alter
        phoff, = struct.unpack_from("<Q", data, 32)
        phentsize, phnum = struct.unpack_from("<HH", data, 54)
        for n in range(phnum):
            kind, flags, offset, vaddr, _, filesz, _, _ = struct.unpack_from("<IIQQQQQQ", data, phoff + n * phentsize)
            if kind == 1 and flags & 1 and vaddr <= site < vaddr + filesz:
                struct.pack_into("<I", data, offset + site - vaddr, bl(site, target))
    with tempfile.NamedTemporaryFile(delete=False) as file:
        file.write(data)
    os.chmod(file.name, 0o700)
    try:
        code = subprocess.run([file.name], timeout=20).returncode
    except subprocess.TimeoutExpired:
        return "no end in 20 s"
    finally:
        os.unlink(file.name)
    return f"status {code}" if code >= 0 else f"signal {-code}"


if __name__ == "__main__":
    antt = str(Path(sys.argv[1]).resolve())
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda name: check(antt, name), CONTROLS))
    for good, line in results:
        print("pass" if good else "FAIL", line)
    if len(sys.argv) > 2:
        elf = Path(sys.argv[2]).read_bytes()
        for name in CONTROLS:
            if name == "nothing" or CONTROLS[name][2]:
                print(f"run  {name}: {execute(elf, name)}")
    sys.exit(not all(good for good, _ in results))
