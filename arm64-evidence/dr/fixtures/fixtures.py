#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check every core fixture of antt/fixtures with each kernel of antt-core.

  python3 fixtures.py ANTT_CORE FIXTURES -o results.tsv [--kernels new,proved]

A fixture's first line says what it expects: `accept`, or `reject [Kind] definition`. One run of one file ends as
`accepted`, `policy` (refused only because it has axioms that nothing allows), `rejected` (on meaning, with the
kind and definition that antt-core names), `input` (antt-core takes no text that declares a name under `Prim`; no
kernel is asked), or `none`: a limit, a timeout or a crash, which is none of the others.

The controls make a positive false and repair a negative; each kernel has to change its answer. The script ends with
1 if a control does not, or if the files that do not end as their headers say are not exactly the known ones.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from repairs import REPAIRS

POLICY = re.compile(r"these have no proof, and --allow-axioms .*? does not name them: (.*)")
FAULT = re.compile(r'antt-core: ".*?": (?:(?P<name>.*?): )??(?P<at>\d+:\d+): (?P<kind>\w+): ')
HEADER = re.compile(r"-- expect: (accept|reject \[(\w+)\]\s*(\S*))")
# Kinds that the text format's reader finds, before any kernel is asked.
FRONT = {"Parse", "UnboundName", "AmbiguousName", "NotStrictlyPositive"}
# A positive made false and a negative repaired: (fixture, text, another text, what each kernel then says).
CONTROLS = [
    ("accept/signatures/Nat", "addTwoTwo : EqN (add two two) four", "addTwoTwo : EqN (add two two) sixteen", "rejected"),
    ("reject/core/ALetThatStandsAsATypeBindsWhatIsOfAnotherType", "let x : A = b in A", "let x : B = b in A",
     "accepted"),
]


# The positives that antt-core takes from no input. With the negatives of repairs.py under the proved kernel, these are
# all that may end otherwise than their headers say.
PRIM = ["accept/core/OwnConstructorNamedPrimTwin", "accept/core/UsersNameUnderPrimTwin"]


def run(binary, kernel, path, allow=()):
    words = [binary, "--kernel", kernel, *(["--allow-axioms", ",".join(allow)] if allow else []), path]
    try:
        done = subprocess.run(words, capture_output=True, text=True, timeout=600, errors="replace")
    except subprocess.TimeoutExpired:
        return ("none", "timeout", "")
    if done.returncode == 0:
        return ("accepted", "", "")
    said = done.stderr + done.stdout
    if "no input may declare a name under Prim" in said:
        return ("input", "", "")
    if done.returncode != 1:
        return ("none", f"status {done.returncode}", "")
    axioms = POLICY.search(said)
    if axioms and not allow:
        return ("policy", axioms.group(1).strip(), "")
    fault = FAULT.search(said)
    if not fault:
        return ("none", "no reason read: " + " ".join(said.split())[:200], "")
    return ("rejected", fault["kind"], (fault["name"] or "").strip('"'))


def judge(binary, kernels, path):
    """What the file expects, and for each kernel how it ends and, after a policy refusal, how it ends with the
    axioms that it names allowed."""
    expected = HEADER.match(path.read_text().split("\n", 1)[0])
    if not expected:
        raise SystemExit(f"no expectation in {path}")
    found = {}
    for kernel in kernels:
        first = run(binary, kernel, path)
        then = run(binary, kernel, path, first[1].split(", ")) if first[0] == "policy" else first
        found[kernel] = (first, then)
    return expected, found


def right(expected, then):
    if expected.group(1) == "accept":
        return then[0] == "accepted"
    kind, name = expected.group(2), expected.group(3)
    return then[0] == "rejected" and then[1] == kind and (not name or then[2] == name)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("antt_core")
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--kernels", default="new,proved")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    kernels = args.kernels.split(",")
    paths = sorted(p for side in ("accept", "reject") for p in (args.fixtures / side).rglob("*.core.antt"))
    with ThreadPoolExecutor(args.jobs) as pool:
        all_found = list(pool.map(lambda p: judge(args.antt_core, kernels, p), paths))
    rows, counts, differ, wrong = [], Counter(), Counter(), []
    for path, (expected, found) in zip(paths, all_found):
        name = str(path.relative_to(args.fixtures)).removesuffix(".core.antt")
        side = name.split("/")[0]
        cells = [name, expected.group(1)]
        for kernel in kernels:
            first, then = found[kernel]
            counts[side, kernel, first[0]] += 1
            if not right(expected, then):
                wrong.append((name, kernel, then))
            shown = " ".join(word for word in then if word)
            cells.append(f"policy, then {shown}" if first[0] == "policy" else shown)
        if len(kernels) == 2:
            one, two = (found[k] for k in kernels)
            if one == two:
                how = "same"
            elif (one[1][0] == "accepted") != (two[1][0] == "accepted"):
                how = "one accepts what the other rejects"
            elif one[1][0] == two[1][0] == "rejected" and one[1][2] == two[1][2]:
                how = "another kind, same definition"
            else:
                how = "other difference"
            differ[how] += 1
            cells.append(how)
        rows.append("\t".join(cells))
    failed = []
    header = ["fixture", "expects", *kernels, *(["kernels"] if len(kernels) == 2 else [])]
    args.output.write_text("\n".join(["\t".join(header), *rows]) + "\n")
    for side in ("accept", "reject"):
        for kernel in kernels:
            print(f"{side}, kernel {kernel}: {sum(v for k, v in counts.items() if k[:2] == (side, kernel))} files: "
                  + ", ".join(f"{counts[side, kernel, what]} {what}" for what in ("accepted", "policy", "rejected", "input", "none")))
    for kernel in kernels:
        rejected = [e.group(2) in FRONT for e, f in all_found if f[kernel][1][0] == "rejected"]
        print(f"rejected, kernel {kernel}: {rejected.count(False)} by the kernel, {rejected.count(True)} by the reader "
              "before a kernel is asked")
    if len(kernels) == 2:
        print("kernels: " + ", ".join(f"{v} {k}" for k, v in sorted(differ.items())))
    changes = [(*c, True) for c in CONTROLS] + [(f"reject/{n}", old, new, "accepted", False) for n, old, new in REPAIRS]
    # A repair for each negative that the kernels name differently, and for no other.
    if len(kernels) == 2:
        apart = {str(p.relative_to(args.fixtures)).removesuffix(".core.antt")
                 for p, (_, f) in zip(paths, all_found) if f[kernels[0]] != f[kernels[1]]}
        if apart != {f"reject/{n}" for n, _, _ in REPAIRS}:
            failed.append(f"the kernels differ on other fixtures than repairs.py lists: {sorted(apart)}")
    repaired = Counter()
    for name, old, new, wanted, shown in changes:
        text = (args.fixtures / f"{name}.core.antt").read_text()
        if text.count(old) != 1:
            failed.append(f"the text to change is not once in {name}")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            changed = Path(tmp) / "Control.core.antt"
            changed.write_text(text.replace(old, new))
            for kernel in kernels:
                before = run(args.antt_core, kernel, args.fixtures / f"{name}.core.antt")[0]
                after = run(args.antt_core, kernel, changed)
                if after[0] != wanted or before != ("rejected" if wanted == "accepted" else "accepted"):
                    failed.append(f"{name}, kernel {kernel}: {before} then {after}")
                elif shown:
                    print(f"control, kernel {kernel}: {name} changed: {before} then {after[0]}")
                else:
                    repaired[kernel] += 1
    for kernel in kernels:
        print(f"repaired negatives that kernel {kernel} accepts: {repaired[kernel]} of {len(REPAIRS)}")
    known = {(name, kernel, "input") for name in PRIM for kernel in kernels}
    if "proved" in kernels:
        known |= {(f"reject/{name}", "proved", "rejected") for name, _, _ in REPAIRS}
    seen = {(name, kernel, then[0]) for name, kernel, then in wrong}
    failed += [f"not as its header says, and not known: {item}" for item in sorted(seen - known)]
    failed += [f"known, but not seen: {item}" for item in sorted(known - seen)]
    for item in failed:
        print("FAILED:", item)
    print(f"not as the fixture says (after allowing named axioms): {len(wrong)}")
    for item in wrong[:40]:
        print("  ", *item)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
