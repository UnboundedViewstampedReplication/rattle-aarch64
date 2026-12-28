#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the file, the conditions or a statement, and see that the checker refuses the proof.

usage: broken.py ANTT PROJECT    PROJECT is the folder that check.sh prepares

A control passes if the checker refuses the declarations named here. The edits are made in a copy of the project.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def control(antt, project, name, module, edits, expected, edited=None):
    """Make the edits in EDITED, or else in MODULE, and check MODULE. The declarations that depend on a refused one are
    not checked, so EXPECTED names the first to be refused."""
    with tempfile.TemporaryDirectory(prefix="control-", dir=project.parent) as folder:
        folder = Path(folder)
        shutil.copytree(project / "src", folder / "src")
        shutil.copy(project / "antt-project.json", folder)
        path = folder / f"src/{edited or module}.antt"
        text = path.read_text()
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f"{name}: {old!r} is {text.count(old)} times in {path.name}")
            text = text.replace(old, new)
        path.write_text(text)
        run = subprocess.run([antt, "check", f"src/{module}.antt"], cwd=folder, capture_output=True, text=True,
                             timeout=900)
    out = run.stdout + run.stderr
    if not re.search(rf"^src/{module}\.antt: \d+ declaration\(s\) admitted, \d+ rejected, 0 with holes", out, re.M):
        raise SystemExit(f"{name}: no summary\n{out[-3000:]}")
    refused = {found for line in re.findall(r"^src/\w+\.antt:\d+:\d+: (?!note|warning|DependsOn)\w+: .*", out, re.M)
               for found in re.findall(r"\bin `(\w+)`", line)}
    good = run.returncode == 1 and expected <= refused if expected else run.returncode == 0 and not refused
    told = f"refused {', '.join(sorted(refused))}" if refused else "accepted"
    return good, f"{name}: {told}" + ("" if good else f"\n{out[-3000:]}")


def word(name, before, old, new, refused="starts_with_headers"):
    """The file with one 64-bit word changed. The text before it says which one is meant."""
    return name, "LoopFile", [(f"{before}{old},", f"{before}{new},")], {refused}, "LongestPieces"


HEADER = "words_0_0 = [ 282584257676671, 0, "
TEXT = "0, 0, 0, 65536, 65536, 65536, "  # What the header has between its first and its second part to load.
STACK = "17179869186, 520, 520, 520, 160, 160, 8, "
CODE = "no_writable_code : (g : Segment) → g ∈ elf.segments → "
LAYOUT = "canonical : IsCanonical bytes bounds %d sections"
STEPS = "→ Undisturbed h (linux_with allocator) %d (ProcessImage-machine x boot launch) b"
CONTROLS = [
    ("nothing", "Recorded", [], set()),

    # The file.
    word("the header is for x86-64", HEADER, 3 | 183 << 16 | 1 << 32, 3 | 62 << 16 | 1 << 32),
    word("the entry is one instruction later", HEADER + "4306960387, ", 65536, 65540),
    word("the code may not run", TEXT, 1 | 5 << 32, 1 | 4 << 32),
    word("the code may be written", TEXT, 1 | 5 << 32, 1 | 7 << 32),
    word("the stack may run", STACK, 0x6474E551 | 6 << 32, 0x6474E551 | 7 << 32),
    word("one bit of the first instruction", "", 10448388933644452851, 10448388933644452850, "first_words"),
    ("the layout enters between two instructions", "LoopFile",
     [(LAYOUT % 65536, LAYOUT % 65538)], {"canonical"}),
    ("the layout enters in the data", "LoopFile",
     [(LAYOUT % 65536, LAYOUT % 131072)], {"canonical"}),
    ("a launch with no arguments", "LoopFile",
     [("args = [ map (Bits.ofNat 8) [ 108, 111, 110, 103, 101, 115, 116 ] ];", "args = [];")], {"plain_is_valid"}),

    # The conditions on a file. Without any one of them the theorem does not follow.
    ("a file whose stack may run", "Closed",
     [("no_running_stack : elf.executableStack ≡ false",
       "no_running_stack : elf.executableStack ≡ elf.executableStack")],
     {"no_running_stack"}),
    ("a file with code that may be written", "Closed",
     [(CODE + "(g.writable && g.executable) ≡ false", CODE + "g.writable ≡ g.writable")], {"no_writable_code"}),
    ("a file that names a linker", "Closed",
     [("needs_no_linker : elf.interpreter ≡ none", "needs_no_linker : elf.interpreter ≡ elf.interpreter")],
     {"can_be_launched"}),
    ("code in a segment that may not run", "Closed",
     [("segment.executable ≡ true", "segment.executable ≡ segment.executable")], {"code_in"}),
    ("code at any address", "Closed", [("address % 4 ≡ 0", "address % 4 ≡ address % 4")], {"code_in"}),
    ("code that ends after the file's part", "Closed",
     [("address + 4 ≤ segment.addr", "address + 3 ≤ segment.addr")], {"code_in"}),

    # What is claimed.
    ("the next word is run", "Closed",
     [("word_in file (offset_in code.segment address)",
       "word_in file (offset_in code.segment address + 4)")], {"is_running"}),
    ("a segment has the byte of the next address", "Closed",
     [("to ≡ Segment-byte g file address", "to ≡ Segment-byte g file (address + 1)")], {"loads_exactly"}),
    ("an access that the segment allows is a fault", "Closed",
     [("g.executable kind ≡ false", "g.executable kind ≡ true")], {"loads_exactly"}),
    ("five steps are enough", "Closed",
     [(STEPS % 6, STEPS % 5)], {"loads_exactly"}),
    ("the stack has one more byte", "Closed", [("address < x.stackTop", "address ≤ x.stackTop")],
     {"reaches_stack"}, "Process"),
    ("the first instruction is another", "LoopFile", [("x.regs 0x910003f3 b", "x.regs 0x910003f4 b")],
     {"starts_with_mov"}),

    # The recorded launch. ../launch/controls.py alters more of such a record.
    ("a record that starts one instruction later", "Recorded",
     [("\npc = 280745683845120\n", "\npc = 280745683845124\n")], {"parsed"}, "Observed"),
    ("a record of another file", "Recorded", [("65536, 64, 1024, ", "65536, 64, 1032, ")], {"in_headers"}, "Observed"),
]

if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
