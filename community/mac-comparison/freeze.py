#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the comparison inputs offline. Compilation is a separate step."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = {
    "hello": (["hello.rt"], "Hello from a Mac followed by newline, exit 0"),
    "contract": (["wrong.crates", "wrong.rt"], "prove must reject 43 against 42, no output file"),
    "project": (["app.crates", "caller.rt", "multiply.rt"], "10 then 12 after replacing twice(5) with twice(6) in a copy"),
    "library": (["library.crates", "multiply.rt"], "check the crate without main, record archive output separately"),
    "live": (["live.json"], "use native templates with this common edit trace, expect 0,10,17,17,27"),
    "test": (["fail.rt"], "one discovered test fails its assertion, distinguish build failures"),
}
STATUSES = ("passed", "failed", "unsupported", "skipped", "not_run")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root):
    pin = json.loads((root / "pins.json").read_text())
    folder = root / "fixtures"
    needed = {name for files, _ in CASES.values() for name in files}
    actual = {f.name: digest(f) for f in folder.iterdir() if f.is_file()}
    if needed != actual.keys() or pin["inputs"] != actual:
        raise ValueError("fixture set or contents differ from the frozen comparison")
    return pin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new", type=Path, help="write a blank results file without overwriting one")
    parser.add_argument("--formulas", nargs=2, type=Path, metavar=("OURS", "MPE"))
    args = parser.parse_args()
    pin = verify(HERE)
    if args.formulas:
        for key, path in zip(("ours", "mpe"), args.formulas):
            if digest(path) != pin[key]["sha256"]:
                parser.error(f"{key} formula is not the pinned formula")
    if args.new:
        rows = [dict(port=port, case=name, inputs=files, expected=expected,
                     mode=mode, status="not_run", log="", reason="")
                for port in ("ours", "mpe") for name, (files, expected) in CASES.items()
                for mode in ("default", "explicit_proof")]
        with args.new.open("x", encoding="utf-8") as stream:
            json.dump(dict(pins=pin, statuses=STATUSES, rows=rows), stream, indent=2)
            stream.write("\n")
    print(f"{len(CASES)} cases, {len(pin['inputs'])} pinned inputs. No compiler run.")


if __name__ == "__main__":
    main()
