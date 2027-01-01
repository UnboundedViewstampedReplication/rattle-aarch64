#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the proofs of rights/, and that AnTT refuses each of the 14 cases with another verdict.

usage: rights.py ANTT TREE    TREE is the folder that ../contract/tree.sh prepares"""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys

SRC = Path(__file__).resolve().parent / "rights"
LIMITS = ["--step-limit", "400000000000", "--memory-limit", "9GiB", "-j", "4"]
STATED = re.compile(r"^  pub (\w+) : (?:\(.*?\) → )?IsVerdict (\(.*?\)|\[.*?\]|\w+) \((exits \d+|refused \w+)\)$", re.M)


def cases():
    """The 14 cases, as Cases.antt has them: the name, the instruction words, and the verdict."""
    text = (SRC / "Cases.antt").read_text()
    named = {}

    def words(code):
        *heads, last = [part.strip() for part in code.split("∷")]
        rest = named[last] if last in named else [int(word, 0) for word in last.strip("[] ").split(",") if word.strip()]
        return [named[head] if head in named else int(head, 0) for head in heads] + rest
    for name, kind, value in re.findall(r"^abbrev pub (\w+) : (ℕ|List ℕ)\n\1 = (.*)$", text, re.M):
        named[name] = int(value, 0) if kind == "ℕ" else words(value)
    found = [(name, words(code.strip("()")), verdict) for name, code, verdict in STATED.findall(text)]
    allowed = sum(verdict.startswith("exits") for *_, verdict in found)
    if (allowed, len(found) - allowed) != (3, 11): raise SystemExit(f"FAIL {allowed} of {len(found)} cases allowed, not 3 of 14")
    return found


def project(root, folder):
    """DR03's project with these modules instead of its own, which are mounted beside them."""
    if (root / folder).exists(): shutil.rmtree(root / folder)
    (root / folder / "src").mkdir(parents=True)
    settings = json.loads((root / "closed/antt-project.json").read_text())
    settings.update(name="InstructionRights", mounts=dict(settings["mounts"], ClosedImage="../closed"))
    (root / folder / "antt-project.json").write_text(json.dumps(settings, indent=2))
    for path in SRC.glob("*.antt"): shutil.copy(path, root / folder / "src")
    (root / folder / "src/Lib.antt").write_text("".join(f"pub mod {path.stem}\n" for path in sorted(SRC.glob("*.antt"))))
    return root / folder / "src"


def main(antt, tree):
    root = tree / "rattle"
    env = dict(os.environ, ANTT_CACHE_DIR=str(tree / "cache"), LC_ALL="C.UTF-8")

    def check(folder, module):
        run = subprocess.run([antt, "check", *LIMITS, f"{folder}/src/{module}.antt"], cwd=root, env=env, capture_output=True,
                             text=True)
        out = run.stdout + run.stderr
        found = re.search(rf"^{folder}/src/{module}\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes", out, re.M)
        if not found or re.search(r"^axiom |rests on.*axiom", out, re.M): raise SystemExit(f"FAIL {module}\n{out[-3000:]}")
        refused = re.findall(r"^\S+\.antt:\d+:\d+: (?!note|warning|DependsOn)(\w+): (?:in `([^`]+)`)?", out, re.M)
        return run.returncode, int(found[1]), int(found[2]), refused, out

    print("== The rights of short runs of instructions", flush=True)
    project(root, "rights")
    for module in ["Rights", "Cases", "Granted"]:
        code, admitted, rejected, _, out = check("rights", module)
        if code or rejected or not admitted: raise SystemExit(f"FAIL {module}\n{out[-3000:]}")
        print(f"PASS {module}: {admitted} declarations, 0 rejected, no hole and no axiom", flush=True)
    table = cases()
    for name, words, verdict in table: print(f"PASS {name}: {verdict}, {' '.join(f'{word:08x}' for word in words) or 'no words'}")

    altered = project(root, "rights-altered") / "Cases.antt"

    def other(stated):
        verdict = stated[3]
        wrong = f"exits {int(verdict[6:]) + 1}" if verdict.startswith("exits") else "refused no_end"
        return stated[0][:-len(verdict) - 1] + wrong + ")"
    text, count = STATED.subn(other, altered.read_text())
    altered.write_text(text.replace("Verdict, exits,", "Verdict, exits, no_end,", 1))
    code, _, rejected, refused, out = check("rights-altered", "Cases")
    if code != 1 or count != 14 or rejected != 14 or sorted(refused) != sorted(("TypeMismatch", name) for name, *_ in table):
        raise SystemExit(f"FAIL the altered cases\n{out[-3000:]}")
    print("PASS with another verdict, each of the 14 is refused")
    shutil.rmtree(altered.parent.parent)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
