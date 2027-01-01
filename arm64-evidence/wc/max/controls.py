#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""State the maximum of the same six words with another branch, and see what the checker says.

usage: controls.py ANTT PROJECT    PROJECT is the folder that check.sh prepares, with the modules of ../src

Each control checks a copy of the project. A control passes if the checker refuses the declarations named here, or,
for `b.ls`, if it accepts them all: that branch goes another way only for equal numbers.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

MNEMONICS = {"Equal": "eq", "NotEqual": "ne", "AboveOrEqual": "hs", "Negative": "mi", "NotNegative": "pl",
             "Unordered": "vs", "Ordered": "vc", "Above": "hi", "BelowOrEqual": "ls", "GreaterOrEqual": "ge",
             "Less": "lt", "Greater": "gt", "LessOrEqual": "le"}
# The places where Maximum.antt states and proves the maximum of the code with `b.lo`.
STATED = ["chosen Below a b", "Code Below setting.image", "(returns Below code)"]


def conditions():
    for name, mnemonic in MNEMONICS.items():
        edits = [(old, old.replace("Below", name)) for old in STATED]
        refused = set() if name == "BelowOrEqual" else {"below_is_maximum", "maximum"}
        yield f"b.{mnemonic} for b.lo", "Maximum", edits, refused


CONTROLS = [("nothing", "Maximum", [], set()), *conditions(),
            ("one bit of the branch's word", "Maximum", [("0x54000040 +", "0x54000041 +")], {"decoded"}),
            ("one bit of the branch in the image", "MaximumExample",
             [("0x43, 0x00, 0x00, 0x54", "0x42, 0x00, 0x00, 0x54")], {"code"}),
            ("b.hs in the image and its proof", "MaximumExample",
             [("0x43, 0x00, 0x00, 0x54", "0x42, 0x00, 0x00, 0x54"), ("0x43 0x00 0x00 0x54", "0x42 0x00 0x00 0x54")], {"code"})]


def control(antt, project, name, module, edits, expected, edited=None):
    with tempfile.TemporaryDirectory(prefix="max-control-", dir=project.parent) as folder:
        folder = Path(folder)
        shutil.copytree(project / "src", folder / "src")
        shutil.copy(project / "antt-project.json", folder)
        path = folder / f"src/{edited or module}.antt"
        text = path.read_text()
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f"{name}: {old!r} is {text.count(old)} times in {path.name}")
            text = text.replace(old, new)
        path.write_text(text)
        run = subprocess.run([antt, "check", f"src/{module}.antt"], cwd=folder, capture_output=True, text=True,
                             timeout=600)
    out = run.stdout + run.stderr
    summary = re.search(rf"^src/{module}\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes", out, re.M)
    if not summary:
        raise SystemExit(f"{name}: no summary\n{out[-3000:]}")
    refused = set(re.findall(rf"^src/{module}\.antt:\d+:\d+: \w+: in `(\w+)`", out, re.M))
    for names in re.findall(rf"^src/{module}\.antt:\d+:\d+: DependsOnUnadmitted: .*: ([\w, ]+)$", out, re.M):
        refused |= set(names.split(", "))
    good = (run.returncode != 0 and expected <= refused) if expected else (run.returncode == 0 and not refused)
    told = f"refused {', '.join(sorted(refused))}" if refused else "accepted"
    return good, f"{name}: {told}" + ("" if good else f"\n{out[-3000:]}")


if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
