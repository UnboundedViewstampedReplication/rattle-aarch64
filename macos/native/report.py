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


def report(record, executable, objects=()):
    lines = [f"excluded: foreign object {path.name}" for path in objects]
    with executable.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    inputs = record["inputs"]
    if actual != inputs["output"]:
        return lines + ["excluded: no record's successful try wrote this executable"]
    lines.append(f"checked MIR {inputs['verdict.mir']}, image {inputs['image']}, "
                 f"writer {record['writer']} {inputs['linker']}")
    transformed = inputs.get("transformed.mir")
    lines.append(f"transformed MIR {transformed}" if transformed else
                 "the compiler didn't write the transformed MIR, so no claim names it")
    lines.append(f"try {record['attempt']}, compiled by {record['compiled_by']}")
    lines.extend("retry: " + note for note in record["retries"])
    lines.extend(f"excluded: {caller} starts a thread" for caller in record["thread_starts"])
    lines.append(record["coverage"])
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, help="what rattle-mac --record wrote")
    parser.add_argument("executable", type=Path)
    parser.add_argument("--object", type=Path, action="append", default=[],
                        help="an object that the executable links beside the checked program")
    args = parser.parse_args()
    print("\n".join(report(json.loads(args.record.read_bytes()), args.executable, args.object)))


if __name__ == "__main__":
    main()
