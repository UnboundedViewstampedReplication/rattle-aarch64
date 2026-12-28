#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check both calls of `larger`: the certificate of each, and the helper's contract for all inputs. Then see what is refused.

usage: arms.py ANTT TREE    TREE is the folder that ../contract/tree.sh prepares

The certificates and the way to check them are those of ../cases. Helper and Arms are the same text for both calls, and are
checked for each against the program that the checker reads from that call's source."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "cases"))
import check as cases
from altered import IMAGE, LIMITS, PROGRAM, TEXT, control

CASES = [line.split() for line in (HERE / "cases.txt").read_text().splitlines() if line and line[0] != "#"]
SOURCE = {case: (HERE / case / f"{case}.rt").read_text() for case, *_ in CASES}
CALL = """-- SPDX-License-Identifier: Apache-2.0

-- What this call's own source and cases.txt say, beside what `Arms` says of every call.

from BoundImage.Arms use helper
from BoundImage.Certificate use status
from BoundImage.Helper use Holds
from Prim.Native.Nat use max, ℕ
from native.Bool use ltb
from std.Bool use {taken}
from std.Path use refl, ◌≡◌

-- The helper's clause as AnTT itself reads it.
pub own_clause : (a b result : ℕ) → Holds helper.ensures a b result ≡ ({clause})
own_clause _ _ _ = refl

-- The numbers in `main` take this arm, and `main` returns what the helper promises of them.
pub takes_this_arm : ltb {a} {b} ≡ {taken}
takes_this_arm = refl

pub is_same_status : max {a} {b} ≡ status
is_same_status = refl
"""


def add_arms(src, case):
    clause = re.search(r"fn larger\(.*\n +ensures \{ (.*) \}\n", SOURCE[case])[1]
    a, b = re.search(r"^    larger\((\d+), (\d+)\)$", SOURCE[case], re.M).groups()
    for module in ["Helper", "Arms"]:
        shutil.copy(HERE / f"{module}.antt", src)
    (src / "Call.antt").write_text(CALL.format(clause=clause, a=a, b=b, taken={"then": "true", "else": "false"}[case]))
    with open(src / "Lib.antt", "a") as lib:
        lib.write("pub mod Arms\npub mod Call\npub mod Helper\n")
    return f"larger({a}, {b})"


def certified(antt, tree, env, jobs, case, status, digest):
    line = cases.certified(antt, tree, env, jobs, case, status, digest, HERE)
    call = add_arms(tree / f"rattle/case-{case}/src", case)
    counts = [cases.check(antt, tree / "rattle", f"case-{case}", module, env, jobs) for module in ["Helper", "Arms", "Call"]]
    return f"{line}\nPASS {case}: {call} takes the `{case}` arm, and the helper keeps its contract for all inputs, " \
           f"{'+'.join(map(str, counts))} declarations"


def refused_arms(antt, tree, env, folder):
    """The declarations of Arms that the checker refuses, without those that only rest on them."""
    run = subprocess.run([antt, "check", *LIMITS, f"{folder}/src/Arms.antt"], cwd=tree / "rattle", env=env,
                         capture_output=True, text=True)
    out = run.stdout + run.stderr
    errors = re.findall(r"^\S+\.antt:\d+:\d+: (?!note|warning|DependsOn)(\w+): (?:in `([^`]+)`)?", out, re.M)
    refused = {name for _, name in errors}
    summary = re.search(r"/Arms\.antt: \d+ declaration\(s\) admitted, (\d+) rejected, 0 with holes", out)
    if not summary or run.returncode != bool(errors) or bool(int(summary[1])) != bool(errors) or \
            errors and ("DependsOnUnadmitted" not in out or "is_kept" not in out):
        raise SystemExit(f"{folder}: no clear verdict on Arms\n{out[-3000:]}")
    return refused


WRONG_ELSE = [("else { a }", "else { b }")]
WRONG_THEN = [("{ b } else", "{ a } else")]
CLAUSE = "result ≡ max a b"
OTHER_NAMES = [("larger(a: u8, b: u8)", "larger(left: u8, a: u8)"), (CLAUSE, "result ≡ max left a"),
               ("if a < b { b } else { a }", "if left < a { a } else { left }")]
CONDITION = [("    ensures { " + CLAUSE, "    requires { a ≤ b }\n    ensures { " + CLAUSE)]
# What changes, the case, the edits, what is made again, the edits of modules, and what is refused of Certificate and of Arms.
CONTROLS = [
    ("a wrong `else` arm, all made again", "then", WRONG_ELSE, IMAGE, {}, set(), {"else_arm"}),
    ("a wrong `else` arm, all made again", "else", WRONG_ELSE, IMAGE, {}, {"meets_contract"}, {"else_arm"}),
    ("a wrong `then` arm, all made again", "then", WRONG_THEN, IMAGE, {}, {"meets_contract"}, {"then_arm"}),
    ("a wrong `then` arm, all made again", "else", WRONG_THEN, IMAGE, {}, set(), {"then_arm"}),
    ("the smaller number, all made again", "then", [("a < b", "b < a")], IMAGE, {}, {"meets_contract"}, {"then_arm", "else_arm"}),
    ("a false contract of the helper", "then", [(CLAUSE, "result ≡ max a a")], PROGRAM, {}, set(), {"is_helper"}),
    ("a false contract of the helper, also in the proof", "then", [(CLAUSE, "result ≡ max a a")], PROGRAM,
     {"Arms": [("greater first_input second_input", "greater first_input first_input")]}, set(), {"meets_contract"}),
    ("a contract of the helper that is not understood", "else", [(CLAUSE, CLAUSE + " ⊎ result ≡ 7")], PROGRAM, {}, set(),
     {"is_helper"}),
    ("a condition on the helper's caller", "else", CONDITION, PROGRAM, {}, set(), {"is_helper"}),
    ("no promise that the helper ends", "else", [("#[total]\nfn larger", "fn larger")], PROGRAM, {}, set(), {"is_helper"}),
    ("other names for the inputs", "then", OTHER_NAMES, PROGRAM, {}, set(), set()),
]
for (case, status, _), (other, *_) in zip(CASES, CASES[::-1]):
    theirs = {module: [tuple((HERE / which / f"{module}.antt").read_text() for which in [case, other])]
              for module in ["Hints", "Pieces"]}
    CONTROLS += [
        ("a false postcondition of `main`", case, [(f"result ≡ {status}", f"result ≡ {int(status) + 1}")], PROGRAM, {},
         {"meets_contract"}, set()),
        (f"the image of {other}", case, [], TEXT, theirs, {"is_the_generator's"}, set()),
    ]


def altered(antt, tree, env, what, case, source, again, data, expected, expected_arms):
    name = f"{case}, {what}"
    good, line = control(antt, tree, name, expected, source, "main", again, data, None,
                         (f"case-{case}", SOURCE[case], f"image-{case}"))
    refused = refused_arms(antt, tree, env, "altered-" + re.sub(r"\W+", "-", name))
    return good and refused == expected_arms, \
        f"{name}: the certificate {line[len(name) + 2:]}, the helper " + \
        (f"refused at {', '.join(sorted(refused))}" if refused else "accepted")


if __name__ == "__main__":
    antt, tree = (Path(arg).resolve() for arg in sys.argv[1:3])
    env = dict(os.environ, ANTT=str(antt), ANTT_CACHE_DIR=str(tree / "cache"), LC_ALL="C.UTF-8")
    print("== The two calls", flush=True)
    # The first run checks all that the two share, and the other takes that from its cache.
    for row in CASES: print(certified(antt, tree, env, "4", *row), flush=True)
    with ThreadPoolExecutor(3) as pool:
        print("== Made again", flush=True)
        for line in pool.map(lambda row: cases.remade(antt, tree, env, *row[:2], HERE), CASES): print(line, flush=True)
        print("== Altered", flush=True)
        results = list(pool.map(lambda row: altered(antt, tree, env, *row), CONTROLS))
    for good, line in results: print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
