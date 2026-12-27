#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate and run two-thread AArch64 litmus tests. Use herdtools7 7.59."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
from itertools import zip_longest

def message(store, load):
    return ["MOV W2,#1", "STR W2,[X0]", *store], [*load, "LDR W4,[X0]"], "1:X3=1 /\\ 1:X4=0"

def buffer(store, load):
    lhs = ["MOV W2,#1", *store, load+" W3,[X1]"]
    rhs = [s.replace("[X0]", "XX").replace("[X1]", "[X0]").replace("XX", "[X1]") for s in lhs[1:]]
    return lhs, [lhs[0], *rhs], "0:X3=0 /\\ 1:X3=0"

def tests():
    for name, store in [
        ("Store", ["STR W2,[X0]"]),
        ("Release", ["STLR W2,[X0]"]),
        ("Dmb", ["STR W2,[X0]", "DMB ISH"]),
        ("Swap", ["SWPAL W2,W4,[X0]"]),
        ("Add", ["LDADDAL W2,W4,[X0]"]),
        ("Cas", ["MOV W4,#0", "CASAL W4,W2,[X0]"])
    ]:
        other = [s.replace("[X0]", "[X1]") for s in store]
        if name == "Dmb":
            other.reverse()
        for load in ["LDR", "LDAR"]:
            yield "SB"+name+load, buffer(store, load)
            yield "MP"+name+load, message(other, [load+" W3,[X1]"])
    for fence in (False, True):
        for other in (False, True):
            barrier = ["DMB ISH"]
            write = (barrier if fence else []) + ["STR W2,[X1]"]
            read = ["LDR W3,[X1]"] + (barrier if other else [])
            yield f"MPDmb{int(fence)}{int(other)}", message(write,read)
    for acquire in (False,True):
        read = "LDAR" if acquire else "LDR"
        yield "LB"+read, ([read+" W2,[X0]", "MOV W3,#1", "STR W3,[X1]"],
                           [read+" W2,[X1]", "MOV W3,#1", "STR W3,[X0]"], "0:X2=1 /\\ 1:X2=1")
    for guard in (False,True):
        # z starts at 0. Upon the requested outcome, W3 initially held 1
        # and the failing CAS replaced that expected value with zero.
        branch = ["CBZ W3,after", "after:"] if guard else []
        yield "CASFail"+str(int(guard)), (
            ["LDR W3,[X0]", "MOV W5,W3", "MOV W2,#1", *branch, "CASAL W3,W2,[X6]", "STR W2,[X1]"],
            ["LDR W3,[X1]", "DMB ISH", "MOV W2,#1", "STR W2,[X0]"],
            "0:X5=1 /\\ 0:X3=0 /\\ 1:X3=1")

def render(name, case):
    left, right, outcome = case
    init = "0:X0=x; 0:X1=y; 0:X6=z; 1:X0=x; 1:X1=y;"
    lines = [f"AArch64 {name}", "{"+init+"}", "P0 | P1;"]
    lines.extend(f"{l} | {r};" for l,r in zip_longest(left,right,fillvalue=""))
    return "\n".join([*lines, f"exists ({outcome})", ""])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--herd", default="herd7")
    parser.add_argument("--dir", type=Path)
    args = parser.parse_args()
    version = subprocess.check_output([args.herd, "-version"], text=True).strip()
    print("herd7", version)
    print("model aarch64.cat")
    cases = dict(tests())
    with tempfile.TemporaryDirectory() as tmp:
        folder = args.dir or Path(tmp)
        folder.mkdir(parents=True,exist_ok=True)
        for name, case in cases.items():
            (folder/(name+".litmus")).write_text(render(name,case))
        cmd = [args.herd, "-model", "aarch64.cat", *sorted(folder.glob("*.litmus"))]
        run = subprocess.run(cmd, capture_output=True, text=True, check=True)
        if run.stderr:
            raise RuntimeError(run.stderr)
        verdicts = dict(re.findall(r"^Observation (\w+) (Sometimes|Never|Always) ",run.stdout,re.M))
        assert set(verdicts)==set(cases), (cases.keys()-verdicts.keys(),run.stdout)
        for name in sorted(cases):
            print(name, verdicts[name], hashlib.sha256(render(name,cases[name]).encode()).hexdigest())

if __name__ == "__main__":
    main()
