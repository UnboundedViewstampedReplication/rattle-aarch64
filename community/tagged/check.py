# SPDX-License-Identifier: Apache-2.0
"""Check Open Rattle's five tagged observations or compare a new 40 row TSV."""

import argparse
import hashlib
import runpy
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
REFERENCE_SHA256 = "d0ca5972f143415c2c59d1a400af16114c3e9b9224c8e2824abe50c317eff23f"
LOW56 = (1 << 56) - 1


def predict(word, initial, memin):
    """Only the five pinned words, with their recorded register sets and addresses."""
    regs = {k: int(v, 16) for k, v in (pair.split("=") for pair in initial.split())}
    memout = "-"
    if word in ("d65f03c0", "d65f00a0"):
        source = "x30" if word == "d65f03c0" else "x5"
        regs["pc"] = regs[source] & LOW56
    else:
        start, data = memin.split(":")
        window = bytearray.fromhex(data)
        base, offset, width = {
            "f940024e": ("x18", 0, 8),
            "f9001a7b": ("x19", 48, 8),
            "a88347d8": ("x30", 0, 16),
        }[word]
        pos = (regs[base] & LOW56) + offset - int(start, 16)
        if len(window) != 256 or not 0 <= pos <= 256 - width:
            raise ValueError("Access outside the recorded window")
        if word == "f940024e":
            regs["x14"] = int.from_bytes(window[pos:pos + 8], "little")
        elif word == "f9001a7b":
            window[pos:pos + 8] = regs["x27"].to_bytes(8, "little")
        else:
            window[pos:pos + 8] = regs["x24"].to_bytes(8, "little")
            window[pos + 8:pos + 16] = regs["x17"].to_bytes(8, "little")
            regs["x30"] += 48
        regs["pc"] += 4
        memout = window.hex()
    out = " ".join(f"{k}={v:x}" if k == "nzcv" else f"{k}={v:016x}"
                   for k, v in regs.items())
    return out, memout, "ok"


def reference():
    compare = runpy.run_path(str(HERE.parent / "compare.py"))
    replay = runpy.run_path(str(HERE.parents[1] / "arm64-evidence/replay35.py"))
    original = list(replay["recordings"](compare["SAMPLE"]))
    extra = (HERE / "tagged.tsv").read_bytes().splitlines(keepends=True)
    # The two returns follow the five original control rows.
    rows = original[:27] + extra[:2] + original[27:] + extra[2:]
    if hashlib.sha256(b"".join(rows)).hexdigest() != REFERENCE_SHA256:
        raise ValueError("Reconstructed cases.tsv differs from the pinned Open Rattle file")
    for row in extra:
        fields = row.decode("ascii").rstrip("\n").split("\t")
        predicted = predict(*fields[4:7])
        for name, want, got in zip(("out", "memout", "end"), predicted, fields[7:]):
            if want != got:
                raise ValueError(f"{fields[0]} {name} differs from prediction")
    return rows, compare["compare"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--export", action="store_true", help="write the 40 archived rows")
    mode.add_argument("--inputs", action="store_true", help="write just the seven input fields")
    mode.add_argument("candidate", nargs="?", type=Path, help="compare all ten fields by id")
    args = parser.parse_args()
    rows, compare = reference()
    if args.export:
        sys.stdout.buffer.writelines(rows)
    elif args.inputs:
        for row in rows:
            sys.stdout.buffer.write(b"\t".join(row.split(b"\t")[:7]) + b"\n")
    elif args.candidate:
        with args.candidate.open("rb") as stream:
            compare(rows, stream)
    else:
        print("35 shared rows + 5 tagged rows reproduce cases.tsv byte for byte.")
        print("5/5 tagged predictions match the archived observations.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as error:
        sys.exit(str(error))
