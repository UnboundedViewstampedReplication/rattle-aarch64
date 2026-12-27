#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the writer, the loader or a file, and see what the checker says.

usage: broken.py ANTT PROJECT    PROJECT is the folder that check.sh prepares, with the modules of ../src

A control passes if the checker refuses the declarations named here. The edits are made in a copy of the project.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "max"))
from controls import control

CONTROLS = [
    ("nothing", "SmallImage", [], set()),
    ("the writer puts the high byte first", "MachORead",
     [("n % 256 ∷ digits width (n / 256)", "digits width (n / 256) ++ [ n % 256 ]")], {"number_digits"}, "MachO"),
    ("the loader reads the high byte first", "MachORead",
     [("some (b + 256 * high.0, high.1)", "some (b * 256 ^ width + high.0, high.1)"), ("◌/◌\n", "◌/◌, ◌^◌\n")],
     {"number_digits"}, "MachO"),
    ("the loader forgets the slide", "MachOFetch",
     [("range (s.address + slide) s.size", "range s.address s.size")], {"contents_at"}, "MachO"),
    ("the loader maps the file one word off", "MachOFetch",
     [("(get_elem? file (s.offset + n))", "(get_elem? file (s.offset + n + 4))")], {"segment_byte"}, "MachO"),
    ("the loader lets segments overlap", "MachOFetch", [("&& leb low s.address ", "")], {"later"}, "MachO"),
    ("the loader lets a segment start anywhere", "MachOFetch",
     [("eqb (s.address % page) 0\n    && ", "")], {"mapped"}, "MachO"),
    ("the code is one word after the entry", "SmallImage",
     [("++ (replicate (s.offset - header_size) 0", "++ (replicate (s.offset - header_size + 4) 0")],
     {"file_size", "word_in_file"}),
    ("one bit of the constant in the words", "Answer", [("0xD2800540, 0xD65F03C0", "0xD2800560, 0xD65F03C0")],
     {"encoded", "exact", "decoded"}),
    ("the Rattle program is one byte shorter", "RattleHeader", [("file_size = 16620136", "file_size = 16620135")],
     {"loads"}),
]

if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
