#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""pair.py MAC INTEL TABLE

Compares what the programs of the common set did on a Mac and on x86-64 Linux, built from one commit and given
the same input bytes. MAC and INTEL are folders that `levels.py collect` wrote. TABLE gets a line for each
program, level and way of running: the SHA-256 of its sources, how it ended and the SHA-256 of both outputs on
each side, and a verdict. A program that a side didn't build has that side's reason, and a program that the
set leaves out has the set's. It refuses results of other sources or other inputs, and it plants one changed
output to see that it is reported. Run it in a checkout that has both sides' commits.
"""
import argparse
import collections
import copy
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
import levels
from levels import corpus

FIELDS = ("program", "level", "way", "inputs_sha256", "verdict", "intel_ending", "intel_stdout", "intel_stderr",
          "mac_ending", "mac_stdout", "mac_stderr", "note")
# Why a program differs where the two systems do. ../mismatches has a small program for each.
PLATFORM = {
    "library/io/extensions": "platform: each system has its own device number of /dev/null",
    "library/net/options": "platform: macOS refuses a multicast send from a socket bound to 127.0.0.1",
    "library/paths/attributes": "gap of the Mac runtime: it does not answer fchownat",
    "library/paths/tree": "platform: APFS refuses a file name that is not UTF-8",
    "library/pointers/heap/rebuild": "platform: the Mac's heap places half megabytes apart",
}


def load(folder, level):
    raw, build = (corpus.load(folder / f"{it}-{level}.json") for it in ("raw", "build"))
    return (build, {it["label"]: it for it in raw["programs"]}, {it["label"]: it for it in build["programs"]})


def sources(tree):
    """The library and the programs in a version of the compiler's folder. The rest is not read by these builds."""
    words = ["git", "rev-parse", f"{tree}:library", f"{tree}:tests"]
    return subprocess.run(words, cwd=levels.ROOT, check=True, capture_output=True, text=True).stdout.split()


def seen(results):
    """The different results of one program, as (ending, stdout digest, stderr digest)."""
    return sorted({(it["ending"], it["stdout"]["sha256"], it["stderr"]["sha256"]) for it in results})


def normalized(rows):
    return sorted({(corpus.ENDINGS.get(ending, ending), out, err) for ending, out, err in rows})


def why(side, made):
    if not made["built"]:
        return f"{side}: {made['step']} failed: {made['reason'].splitlines()[0]}"
    if made["second_try"]:
        return f"{side}: strict O3 refused: {made['second_try'].splitlines()[0]}"
    return ""


def table(manifest, level, mac, intel):
    (mac_about, mac_raw, mac_made), (intel_about, intel_raw, intel_made) = mac, intel
    if sources(mac_about["sources"]) != sources(intel_about["sources"]):
        raise SystemExit(f"{level}: the two sides have other sources: {mac_about['sources']} and {intel_about['sources']}")
    for case in manifest["cases"]:
        name = case["label"]
        inputs = mac_made[name]["inputs"]
        if inputs != intel_made[name]["inputs"]:
            raise SystemExit(f"{level} {case['id']}: the two sides read other sources")
        notes = [why("Intel", intel_made[name]), why("Mac", mac_made[name])]
        for way in corpus.PROTOCOLS:
            sides = [seen(row[way]) if way in row else [] for row in (intel_raw[name], mac_raw[name])]
            one, two = sides
            if not one or not two:
                verdict = " and ".join(it for it, side in zip(("Intel", "Mac"), sides) if not side) + " not built"
            elif len(one) > 1 or len(two) > 1:
                verdict = "runs differ"
            elif one == two:
                verdict = "same"
            elif normalized(one) == normalized(two):
                verdict = "same but for how a panic ends"
            else:
                verdict = "differs"
            cells = [" or ".join(it[n] for it in side) or "-" for side in sides for n in range(3)]
            known = PLATFORM.get(case["id"]) if verdict == "differs" else None
            yield (case["id"], level, way, inputs, verdict, *cells, "; ".join(it for it in (known, *notes) if it) or "-")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("mac", "intel", "table"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    manifest = corpus.load(corpus.MANIFEST)
    rows = []
    for level in levels.COMPARED:
        mac, intel = load(args.mac, level), load(args.intel, level)
        rows += table(manifest, level, mac, intel)
        # One changed output of one program that was the same has to be reported, and nothing else.
        same = next(it for it in table(manifest, level, mac, intel) if it[4] == "same" and it[2] == "declared")
        planted = copy.deepcopy(intel)
        label = corpus.label(f"tests/{same[0]}.rt")
        planted[1][label]["declared"][0]["stdout"]["sha256"] = corpus.digest(b"planted")
        changed = [it[:3] for it, was in zip(table(manifest, level, mac, planted), table(manifest, level, mac, intel))
                   if it != was]
        if changed != [same[:3]]:
            raise SystemExit(f"{level}: the planted difference wasn't reported: {changed}")
        print(f"{level}: a planted change of {same[0]} is reported")
    rows += [(case["id"], "-", "-", "-", "left out", *["-"] * 6, case["why"]) for case in manifest["left_out"]]
    args.table.write_text("".join("\t".join(map(str, row)) + "\n" for row in (FIELDS, *rows)), encoding="utf-8")
    for level in levels.COMPARED:
        for way in corpus.PROTOCOLS:
            counts = collections.Counter(it[4] for it in rows if it[1:3] == (level, way))
            print(f"{level} {way}: " + ", ".join(f"{n} {verdict}" for verdict, n in counts.most_common()))
    for row in rows:
        if row[4] not in ("same", "left out"):
            print(f"  {row[1]} {row[2]} {row[0]}: {row[4]}")
    print(f"{len(manifest['left_out'])} programs of the set are left out")


if __name__ == "__main__":
    main()
