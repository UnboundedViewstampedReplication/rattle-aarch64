#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the source, the contract, the entry point or the image, and see what the checker says of the certificate.

usage: altered.py ANTT TREE    TREE is the folder that check.sh prepares, with its project rattle/contract

The certificate is the same text for every program, so only its data changes. Where the data is stale for a good reason, as
when the image was made from another program, the rest is made again, so that nothing else can be what the checker refuses.
A control passes if the checker refuses exactly the declarations named here, each because two values differ. Where the
program returns no value, `returns_byte` is refused because no pair of equations can prove it."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SOURCE = (HERE / "answer/answer.rt").read_text()
MAIN = "if is_ready() { !base() } else { 7 }"
CLAUSE = "result ≡ 42"
LIMITS = ["--step-limit", "400000000000", "--memory-limit", "9GiB", "-j", "2"]

# What is made again after the source or the entry's name changed: only the text itself, also the program that the front end
# reads from it, or the image too.
TEXT, PROGRAM, IMAGE = "text", "program", "image"


def edited(text, edits, name):
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"{name}: {old!r} is there {text.count(old)} times")
        text = text.replace(old, new)
    return text


def control(antt, tree, name, expected, source=(), entry="main", again=TEXT, data={}, image=None,
            of=("contract", SOURCE, "answer")):
    """SOURCE is the edits of the source, DATA those of the modules, and IMAGE the entry whose image takes the image's place.
    OF is what they are made to: a project of the tree, the source that it is about, and the image, a file in the tree."""
    project, text, made = of
    folder = "altered-" + re.sub(r"\W+", "-", name)
    root = tree / "rattle"
    work = tree / folder
    work.mkdir()
    shutil.copytree(root / project, root / folder)
    src = root / folder / "src"
    (work / "program.rt").write_text(edited(text, source, name))
    env = dict(os.environ, ANTT=str(antt), ANTT_CACHE_DIR=str(tree / "cache"), LC_ALL="C.UTF-8", JOBS="2")

    def make(entry):
        subprocess.run(["bash", HERE / "make.sh", tree, folder, work / "program.rt", entry, work / f"made-{entry}"],
                       env=env, check=True)

    if image:
        make(image)
        theirs = {module: (src / f"{module}.antt").read_text() for module in ["Hints", "Pieces"]}
    if again == IMAGE:
        make(entry)
    elif source or entry != "main" or image:
        # The layout is that of the image.
        file = work / f"made-{image}/file" if image else tree / made
        subprocess.run([sys.executable, "-I", HERE / "data.py", "given", work / "program.rt", entry, src, file], check=True)
        if again == PROGRAM or image:
            value = subprocess.run([antt, "nf", *LIMITS[:2], f"{folder}/src/Lowering.antt", "value"], cwd=root, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
            subprocess.run([sys.executable, "-I", HERE / "data.py", "lowered", src], input=value, check=True)
    if image:
        for module, their in theirs.items():
            (src / f"{module}.antt").write_text(their)
    for module, edits in data.items():
        path = src / f"{module}.antt"
        path.write_text(edited(path.read_text(), edits, name))
    run = subprocess.run([antt, "check", *LIMITS, f"{folder}/src/Certificate.antt"], cwd=root, env=env, capture_output=True,
                         text=True)
    out = run.stdout + run.stderr
    (work / "check.log").write_text(out)
    if not re.search(r"^\S+/Certificate\.antt: \d+ declaration\(s\) admitted, \d+ rejected, 0 with holes", out, re.M):
        raise SystemExit(f"{name}: no summary\n{out[-3000:]}")
    errors = re.findall(r"^\S+\.antt:\d+:\d+: (?!note|warning|DependsOn)(\w+): (?:in `([^`]+)`)?", out, re.M)
    refused = {found for kind, found in errors
               if kind == "TypeMismatch" or (kind, found) == ("ExpectedRecord", "returns_byte")}
    good = refused == expected and len(errors) == len(refused) and run.returncode == (1 if expected else 0)
    good = good and ("DependsOnUnadmitted" in out and "is_bound" in out if expected else True)
    told = f"refused at {', '.join(sorted(refused))}" if refused else "accepted" if not errors else "refused"
    return good, f"{name}: {told}" + ("" if good else f"\n{out[-3000:]}")


def plant(antt, tree, module, name, refused_at, old, new):
    """One statement of MODULE is made false, or loses a premise. The checker must refuse it where its proof doesn't fit."""
    folder = "altered-" + re.sub(r"\W+", "-", name)
    root = tree / "rattle"
    shutil.copytree(root / "contract", root / folder)
    path = root / folder / "src" / f"{module}.antt"
    path.write_text(edited(path.read_text(), [(old, new)], name))
    env = dict(os.environ, ANTT_CACHE_DIR=str(tree / "cache"), LC_ALL="C.UTF-8")
    run = subprocess.run([antt, "check", *LIMITS, f"{folder}/src/{module}.antt"], cwd=root, env=env, capture_output=True,
                         text=True)
    out = run.stdout + run.stderr
    errors = re.findall(r"^\S+\.antt:\d+:\d+: (?!note|warning|DependsOn)(\w+): (?:in `([^`]+)`)?", out, re.M)
    good = errors == [("TypeMismatch", refused_at)] and run.returncode == 1
    told = ", ".join(f"{kind} in {found}" for kind, found in errors) or "accepted"
    return good, f"{name}: {told}" + ("" if good else f"\n{out[-3000:]}")


PLANTS = [
    ("Relation", "a clock that may go back", "clock_never_goes_back",
     "it.clock time ≤ it.clock (suc time)", "it.clock (suc time) ≤ it.clock time"),
    ("Relation", "a clock that may stop", "clock_never_stops",
     "target ≤ it.clock time", "it.clock time ≤ target"),
    ("Runs", "a killed run claimed to have exited", "when_killed",
     "→ ((snapshot now).status ≡ running) × ∥", "→ ((snapshot now).status ≡ exited 42) × ∥"),
    ("Relation", "one run of MIR without fairness", "one_run",
     "(is_fair : Run-Fair run)", "(is_fair : IsNeverKilled run.state)"),
    ("Compared", "ARM64's obligations presented as x86-64's", "original",
     "original : Arm.RunsAs (meant is_bound launch) host.config may_hang first (Arm.linux_with allocator)",
     "original : X64.RunsAs (meant is_bound launch) x_host may_hang x_first x_linux"),
    ("Compared", "ARM64's shared form turned into x86-64's theorem", "carried",
     "carried : Arm.RunsAs (meant is_bound launch) host.config may_hang first (Arm.linux_with allocator)\n"
     "  carried = to_arm (meant is_bound launch) host.config may_hang first (Arm.linux_with allocator) as_shared",
     "carried : X64.RunsAs (meant is_bound launch) x_host may_hang x_first x_linux\n"
     "  carried = to_x86 (meant is_bound launch) x_host may_hang x_first x_linux as_shared"),
]


def controls(pieces):
    first = int(re.search(r"^words_0_0 = \[ \d+, \d+, \d+, (\d+),", pieces, re.M)[1])
    code = re.search(r"^words_7_0 = \[ (\d+),", pieces, re.M)[1]
    entry = lambda at: (f"words_0_0 = [ 282584257676671, 0, 4306960387, {at},")
    later = {"Pieces": [(entry(first), entry(first + 4))]}
    bit = {"Pieces": [(f"words_7_0 = [ {code},", f"words_7_0 = [ {int(code) ^ 1},")]}
    same = "if is_ready() { !!!base() } else { 7 }"
    return [
        ("nothing", set()),
        ("source, a comment", set(), [("// The program", "// This is the program")]),
        ("source, a body with another result, all made again", {"meets_contract"},
         [(MAIN, MAIN.replace("!base", "base"))], "main", IMAGE),
        ("source, a body with another result", {"is_read"}, [(MAIN, MAIN.replace("!base", "base"))]),
        ("source, a body with the same result, program read again", {"is_the_generator's"}, [(MAIN, same)], "main", PROGRAM),
        ("source, a body with the same result, all made again", set(), [(MAIN, same)], "main", IMAGE),
        ("source, a helper that main calls", {"is_read"}, [("    213", "    212")]),
        ("source, a body with a variable, all made again", set(),
         [(MAIN, "let it = !base(); if is_ready() { it } else { 7 }")], "main", IMAGE),
        ("source, a body that overflows, all made again", {"returns_byte", "is_byte", "meets_contract"},
         [(MAIN, "base() + 43")], "main", IMAGE),

        ("contract, a weaker true clause, program read again", set(), [(CLAUSE, "40 < result")], "main", PROGRAM),
        ("contract, a false clause, program read again", {"meets_contract"}, [(CLAUSE, "result ≡ 43")], "main", PROGRAM),
        ("contract, a false clause", {"is_read"}, [(CLAUSE, "result ≡ 43")]),
        ("contract, a clause that is not understood", {"is_read"}, [(CLAUSE, "result ≡ 42 ⊎ result ≡ 43")]),
        ("contract, a condition on the caller", {"is_read"},
         [("    ensures { result ≡ 42 }", "    requires { 1 ≡ 2 }\n    ensures { result ≡ 42 }")]),
        ("contract, no promise to end", {"is_read"}, [("#[total]\nfn main", "fn main")]),
        ("contract, a true one that is not the source's", {"is_read"}, (), "main", TEXT,
         {"Lowered": [("Contract.equal Contract.result", "Contract.at_most Contract.result")]}),

        ("entry, another function with its own image", set(), (), "other", IMAGE),
        ("entry, another function, program read again", {"is_the_generator's"}, (), "other", PROGRAM),
        ("entry, another function", {"is_read"}, (), "other"),
        ("entry, a function with another result type", {"is_read"}, (), "is_ready"),
        ("entry, a name that the source does not have", {"is_read"}, (), "mains"),
        ("entry, one instruction later in the image", {"is_the_generator's", "starts_with_headers"}, (), "main", TEXT, later),
        ("entry, one instruction later in the image and in what the certificate says of it", {"is_the_generator's"}, (), "main",
         TEXT, {**later, "Certificate": [(f"{before} bounds.text", f"{before} (bounds.text + 4)") for before in
                                         ["IsCanonical file bounds", "headers_with bounds", "parsed bounds"]]
                + [("from Prim.Native.Nat use ℕ", "from Prim.Native.Nat use ℕ, ◌+◌")]}),

        ("image, one bit of an instruction", {"is_the_generator's"}, (), "main", TEXT, bit),
        ("image, that of the other function", {"is_the_generator's"}, (), "main", TEXT, {}, "other"),
    ]


if __name__ == "__main__":
    antt, tree = (Path(arg).resolve() for arg in sys.argv[1:3])
    rows = controls((tree / "rattle/contract/src/Pieces.antt").read_text())
    plants = PLANTS
    if sys.argv[3:]:
        rows = [row for row in rows if any(word in row[0] for word in sys.argv[3:])]
        plants = [row for row in plants if any(word in row[1] for word in sys.argv[3:])]
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, tree, *row), rows))
        results += list(pool.map(lambda row: plant(antt, tree, *row), plants))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
