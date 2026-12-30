#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that replay catches a return address one instruction too far ahead."""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from replay import FIELDS, HERE, REFERENCE, read, replay

ROW = 23


def check_call(folder):
    states = []
    for phase in ("before", "after"):
        path = folder / f"{phase}.txt"
        op, word, values = read(path)[ROW - 1]
        if (op, word) != ("bl", 0x94000003):
            raise ValueError(f"{path} row {ROW} expected bl 0x94000003, got {op} {word:#010x}")
        states.append(dict(zip(FIELDS, values)))
    before, after = states
    pc = before["pc"]
    for field, offset in (("pc", 12), ("x30", 4)):
        if after[field] != pc + offset:
            raise ValueError(f"{path} row {ROW} bl {field} expected PC+{offset} "
                             f"({pc + offset}), got {after[field]}")
    return pc


def main():
    replay(HERE)
    check_call(REFERENCE)
    pc = check_call(HERE)
    print(f"PASS row {ROW} BL 0x94000003 on both chips, target PC+12, X30 PC+4")

    with TemporaryDirectory() as name:
        folder = Path(name)
        copyfile(HERE / "before.txt", folder / "before.txt")
        rows = (HERE / "after.txt").read_bytes().splitlines(keepends=True)
        fields = rows[ROW - 1].split(b" ")
        fields[2 + FIELDS.index("x30")] = str(pc + 8).encode("ascii")
        rows[ROW - 1] = b" ".join(fields)
        (folder / "after.txt").write_bytes(b"".join(rows))

        expected = f"after row {ROW} bl x30 expected {pc + 4}, got {pc + 8}"
        try:
            replay(folder)
        except ValueError as error:
            if str(error) != expected:
                raise
            print(f"PASS rejected changed copy, {error}")
        else:
            raise SystemExit(f"FAIL replay accepted row {ROW} with X30 at PC+8")


if __name__ == "__main__":
    main()
