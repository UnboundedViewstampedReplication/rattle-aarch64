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


def report(record, executable, objects=(), mir=None):
    lines = [f"excluded: foreign object {path.name}" for path in objects]
    with executable.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    inputs = record["inputs"]
    if actual != inputs["output"]:
        return lines + ["excluded: no record's successful try wrote this executable"]
    if mir and hashlib.sha256(mir.read_bytes()).hexdigest() != inputs["verdict.mir"]:
        return lines + ["excluded: this isn't the MIR that the record's verdict accepted"]
    lines.append(f"checked MIR {inputs['verdict.mir']}, image {inputs['image']}, "
                 f"writer {record['writer']} {inputs['linker']}")
    transformed = inputs.get("transformed.mir")
    lines.append(f"transformed MIR {transformed}" if transformed else
                 "the compiler didn't write the transformed MIR, so no claim names it")
    lines.append(f"compiler revision {record.get('compiler_revision') or 'not named by the kit'}, "
                 f"compiler {inputs['compiler']}")
    lines.append(f"executable {actual}")
    lines.append(f"try {record['attempt']}, compiled by {record['compiled_by']}")
    lines.extend("retry: " + note for note in record["retries"])
    lines.extend(f"excluded: {caller} starts a thread" for caller in record["thread_starts"])
    lines.extend("unproved: " + step for step in UNPROVED)
    lines.append(record["coverage"])
    return lines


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
