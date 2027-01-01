#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""List the proof steps of one revision: what was checked, in which form, and what was only reused.

  bazel test --profile=run.profile.gz --noslim_profile --experimental_profile_include_target_label TARGET...
  python3 -B arm64-evidence/proof_run.py REVISION --profile run.profile.gz --tests run.log > run.tsv

Several Bazel runs of the revision can be given, in their order. One row for each step and target.
Without --noslim_profile Bazel leaves out short steps, which most of the reused ones are.
`ran` is a check that one of these runs made. `reused` is an answer that Bazel took from its cache,
where an earlier run with the same inputs and tools left it, and `kept` is one that the workspace
still had. The last rows name the proof targets of the arm64 backend that the runs left out. Prints
totals to stderr. Fails if the last result of a test isn't a pass.
"""
import argparse
import bisect
import collections
import gzip
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1] / "rattle"
STEPS = {"RattleContracts": "contracts", "RattleTyping": "typing", "RattleTheorem": "theorem",
         "RattleVerdict": "verdict", "RattleLogic": "logic", "AnttCheck": "library"}
HOW = ("ran", "reused", "kept")
LINE = r"^(//\S+)\s+(\(cached\) )?(PASSED|FAILED TO BUILD|FAILED|NO STATUS|TIMEOUT)"
PROVES = r"(?:theorem_test|verdict_test|antt_library|antt_test|rattle_logic)"


def steps(profile):
    """Every proof step of the run: its kind, its target, and whether a process ran for it."""
    opened = gzip.open if profile.suffix == ".gz" else open
    with opened(profile) as file:
        events = json.load(file)["traceEvents"]
    # A process belongs to the action that covers its start on the same thread.
    inside = collections.defaultdict(list)
    for event in events:
        if (event.get("name") in ("subprocess.run", "Remote.download")
                or event.get("cat") == "local process time"):
            inside[event["tid"]].append((event["ts"], event["name"]))
    for each in inside.values():
        each.sort()
    for event in events:
        mnemonic = event.get("args", {}).get("mnemonic")
        if event.get("cat") != "action processing" or mnemonic not in STEPS:
            continue
        near = inside[event["tid"]]
        first = bisect.bisect_left(near, (event["ts"], ""))
        last = bisect.bisect_right(near, (event["ts"] + event["dur"], "~"))
        names = {name for _, name in near[first:last]}
        how = "reused" if "Remote.download" in names else "ran" if names else "kept"
        yield STEPS[mnemonic], event["args"]["target"], how


def package(target):
    return ROOT / target.removeprefix("//").split(":")[0]


def modules(target):
    folder = package(target)
    return sum(1 for _ in folder.rglob("*.antt")) if folder.is_dir() else 0


def rule(target):
    """The text of the target's rule, up to the next one."""
    build = package(target) / "BUILD.bazel"
    name = target.split(":")[1]
    if not build.is_file():
        return ""
    for text in re.split(r"\n(?=\w+\()", build.read_text()):
        if re.search(rf'\bname = "{re.escape(name)}"', text):
            return text
    return ""


def axioms(target):
    found = re.search(r"\baxioms = \[(.*?)\]", rule(target), re.S)
    return " ".join(re.findall(r'"([^"]+)"', found[1])) if found else ""


def declared():
    """The proof targets of the arm64 backend."""
    for build in sorted((ROOT / "compiler/backend/aarch64").rglob("BUILD.bazel")):
        for name in re.findall(rf'^{PROVES}\(\s*name = "([^"]+)"', build.read_text(), re.M):
            yield f"//{build.parent.relative_to(ROOT)}:{name}"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("revision")
    parser.add_argument("--profile", type=Path, nargs="+", required=True)
    parser.add_argument("--tests", type=Path, nargs="*", default=[],
                        help="the runs' output, with a line for each test")
    args = parser.parse_args()

    best = {}
    for profile in args.profile:
        for step, target, how in steps(profile):
            before = best.get((step, target), HOW[-1])
            best[step, target] = min(before, how, key=HOW.index)
    rows = sorted((step, target, how) for (step, target), how in best.items())
    if not rows:
        parser.exit(1, "no proof step in these profiles\n")
    print(f"# revision {args.revision}")
    print("step\ttarget\thow\tmodules in the folder\taxioms allowed")
    for step, target, how in rows:
        print(step, target, how, modules(target), axioms(target), sep="\t")

    results, fresh = {}, set()
    for log in args.tests:
        for target, cached, result in re.findall(LINE, log.read_text(errors="replace"), re.M):
            results[target] = result
            if not cached:
                fresh.add(target)
    for target, result in sorted(results.items()):
        print("test", target, f"{result}, {'ran' if target in fresh else 'reused'}", "", "", sep="\t")
    seen = {target for _, target, _ in rows} | set(results)
    left = [target for target in declared() if target not in seen]
    for target in left:
        print("left out", target, "", modules(target), "", sep="\t")

    for (step, how), count in sorted(collections.Counter((s, h) for s, _, h in rows).items()):
        print(f"{step}: {count} {how}", file=sys.stderr)
    failed = [target for target, result in results.items() if result != "PASSED"]
    print(f"{len(results)} tests, {len(failed)} not passed; {len(left)} proof targets left out", file=sys.stderr)
    with_axioms = sorted({t for _, t, _ in rows if axioms(t)})
    print(f"targets whose rule allows an axiom: {', '.join(with_axioms) or 'none'}", file=sys.stderr)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
