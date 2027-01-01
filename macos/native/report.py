#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Say what a record of a checked build claims about an executable.

The claims hold only for the bytes that the successful try of that build wrote. Any other
executable, such as one that links a foreign object, gets an exclusion and no claim, even
if it runs.
"""
import argparse
import hashlib
import json
from pathlib import Path


# The steps after the accepted MIR, for which a record names no theorem.
UNPROVED = ("the accepted MIR to the AArch64 image that the code generator wrote",
            "that image to the Mac file that the linker wrote",
            "that file running under the Mac runtime and macOS")
# Said only of a build whose file rattle-mac-check accepted.
CHECKED = ("checked: rattle-mac-check accepted this file beside that image before it was published; "
           "no theorem is named here for the file",
           "checker: its reader is proved in Bazel from the same source; the shipped binary is built "
           "without a proof run")
# By level, what a report says of the theorem about a Mac run of its kind of build. It names
# the theorem with the condition that no driver proves, and never as established.
THEOREMS = {"quick": (
    "mac_follows_quick (aarch64/proofs/refinement/macquick) applies if these bytes have a "
    "HasQuickForm, which no driver proves; it relates a finite run to the specialized program, "
    "and only mac_fair_quick a whole fair run to the source as written"), "o3": (
    "mac_fair_built_beside (aarch64/proofs/refinement/macquick) applies to these bytes: a whole fair run "
    "of them is a behaviour of the program that the MIR optimizer was given, and mac_follows_built_beside "
    "relates a finite run to the compiled program. Both take HasForm, which the compiler's build ensures "
    "of a successful optimizing build, with any number of copies, which the record doesn't count")}
# The premises that no run checks, said with the theorem.
NAMED = {"o3": (
    "not checked here: that the program the MIR optimizer was given is closed and plain, that it's safe "
    "in this launch, that the host suits it and has no vDSO file, that the kernel loads and starts the "
    "file as MacLaunch says, and that the passes before the optimizer keep the program's meaning on a "
    "Mac, which is proved only for Linux's loader. The theorem's foreign code is empty, as in an "
    "ordinary build: a thread start or a foreign object isn't covered")}
# The verdict options of the Quick build that the theorem is about. Any other, such as
# --table-space or --stack-size, changes the layout that it was stated for.
SETTINGS = {"quick": [], "o3": ["-O3", "--whole-program"]}
TRUSTED = ("trusted between the driver's message and the written bytes: that the compiler's image "
           "and transformed MIR are of one try, that the linker writes the image as the executable, "
           "that no file changes after the driver hashes it, and that the objects, instances and link "
           "of the successful try are what HasQuickForm asks for")
# The same between the driver and the theorem about an O3 build.
TRUSTED_O3 = ("trusted between the driver's message and the written bytes: that the compiler's image "
              "and transformed MIR are of one try, that the linker writes the image as the Mac file "
              "that the loader of the theorem loads, that no file changes after the driver hashes it, "
              "and that the kit's compiler is the source whose contract states HasForm")
# The hash of an empty file: the successful try's code wasn't made from a transformed MIR.
NO_MIR = hashlib.sha256(b"").hexdigest()


def loaded(record, reasons):
    """The line of a Quick or O3 build that says what covers the loaded program."""
    if record["level"] in SETTINGS and record["settings"] != SETTINGS[record["level"]]:
        reasons = reasons + [f"other layout or settings: {' '.join(record['settings'])}"]
    if record["inputs"].get("transformed.mir") in (None, NO_MIR):
        reasons = reasons + ["the successful try gave no transformed MIR"]
    if record["thread_starts"]:
        reasons = reasons + ["it starts a thread"]
    if record["level"] not in THEOREMS:
        reasons = reasons + ["no theorem is named for this kind of build"]
    if reasons:
        return "loaded program: not covered: " + "; ".join(reasons)
    return "loaded program: " + THEOREMS[record["level"]]


def report(record, executable, objects=(), mir=None):
    lines = [f"excluded: foreign object {path.name}" for path in objects]
    with executable.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    inputs = record["inputs"]
    reasons = ["it links a foreign object"] if objects else []
    if actual != inputs["output"]:
        lines.append("excluded: no record's successful try wrote this executable")
        if record["level"] in THEOREMS:
            lines.append(loaded(record, reasons + ["no record's successful try wrote it"]))
        return lines
    if mir and hashlib.sha256(mir.read_bytes()).hexdigest() != inputs["verdict.mir"]:
        return lines + ["excluded: this isn't the MIR that the record's verdict accepted"]
    lines.append(f"checked MIR {inputs['verdict.mir']}, image {inputs['image']}, "
                 f"writer {record['writer']} {inputs['linker']}")
    transformed = inputs.get("transformed.mir")
    lines.append(f"transformed MIR {transformed}" if transformed not in (None, NO_MIR) else
                 "the compiler didn't write the transformed MIR, so no claim names it")
    lines.append(f"compiler revision {record.get('compiler_revision') or 'not named by the kit'}, "
                 f"compiler {inputs['compiler']}")
    lines.append(f"executable {actual}")
    lines.append(f"try {record['attempt']}, compiled by {record['compiled_by']}")
    lines.extend("retry: " + note for note in record["retries"])
    lines.extend(f"excluded: {caller} starts a thread" for caller in record["thread_starts"])
    lines.extend("unproved: " + step for step in UNPROVED)
    if record.get("file_check"):
        lines.extend(CHECKED)
    if record["level"] not in THEOREMS:
        return lines + [record["coverage"]]
    lines.append(f"MIR check: passed for MIR {inputs['verdict.mir']}, under the ARM64 Linux model")
    line = loaded(record, reasons)
    if record["level"] == "quick":
        return lines + [line, TRUSTED]
    named = [] if "not covered" in line else [NAMED["o3"]]
    return lines + [line, *named, TRUSTED_O3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, help="what rattle-mac --record wrote")
    parser.add_argument("executable", type=Path)
    parser.add_argument("--object", type=Path, action="append", default=[],
                        help="an object that the executable links beside the checked program")
    parser.add_argument("--mir", type=Path,
                        help="the MIR that --keep-mir kept: refuse the record if it isn't the accepted one")
    args = parser.parse_args()
    lines = report(json.loads(args.record.read_bytes()), args.executable, args.object, args.mir)
    print("\n".join(lines))
    # An exclusion of the whole record ends the list.
    if lines[-1].startswith("excluded: ") and not lines[-1].endswith("starts a thread"):
        parser.exit(1)


if __name__ == "__main__":
    main()
