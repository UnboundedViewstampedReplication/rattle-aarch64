#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""What our AArch64 linker does with a section that is larger or smaller than its batches.

python3 -IB macos/from-antt/linker_test.py WORK    (WORK: a folder that stage1.py has run in)
"""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage1 import Project, read, write

IMPORTS = """from Prim.Native.Nat use ℕ
from Rattle.link.types use Rodata
from RattleLanguage.Options use all
from RattleMini.Linker.Directory use batch, no_entries
from RattleMiniA64.Linker use bytes_for, is_filled, padding
from native.Bool use eqb
from native.List use length
from std.Bool use Bool, false, not, true, ◌&&◌
from std.List use List, [], ◌∷◌
from std.Option use none, some
"""

# 5000 bytes of one batch, which starts where the constants start when there are no pointers.
ROW = "(batch (record { start = 8192; end = 13192; pointers = 0; entries = λ _. no_entries }))"
HINTS = ("(record { sizes = record { pointers = 0; rodata = 5000; text = 0; variables = 0; bss = 0; locals = 0 }; "
         + "; ".join(f"{n} = {ROW}" for n in ("rodata", "text", "variables", "bss", "locals")) + " })")


def padded(used, size, zeros):
    """The padding after `used` bytes of a section of `size` is `zeros` bytes, all zero."""
    return (f"elim (bytes_for {HINTS} (λ _. []) (λ _ _. none) (padding {used} {size})) [ "
            f"| some bytes ↦ eqb (length bytes) {zeros} && all (eqb 0) bytes | none ↦ false ]")


CHECKS = {
    "a section as large as its batches is taken": f"is_filled {HINTS} Rodata 5000",
    "a larger section is taken": f"is_filled {HINTS} Rodata 16384",
    "a smaller section is refused": f"not (is_filled {HINTS} Rodata 4999)",
    "with no room to spare the padding is what it was": padded(16384, 16384, 4096),
    "a larger section gets zeros and nothing else": padded(5000, 16384, 15480),
    # The control: a check that must come out false.
    "control": padded(5000, 16384, 15479),
}


def main():
    work = Path(sys.argv[1]).resolve(strict=True)
    stage = Path(tempfile.mkdtemp(prefix="linker-test.", dir=work))
    write(stage / "antt-project.json", read(work / "stage1.work/antt-project.json"))
    write(stage / "imports", IMPORTS)
    env = dict(os.environ, LC_ALL="C", ANTT_CACHE_DIR=str(work / "antt-cache"))
    project = Project(stage, work / "antt-bin/antt", stage / "imports", 1, env)
    wrong = []
    for number, (name, term) in enumerate(CHECKS.items()):
        project.evaluate(f"Check{number}", "Bool", term)
        found = project.read(f"Check{number}").strip()
        expected = "false" if name == "control" else "true"
        print(f"{'ok' if found == expected else 'FAIL'}: {name}: {found}")
        if found != expected:
            wrong.append(name)
    if wrong:
        sys.exit("error: " + "; ".join(wrong))


if __name__ == "__main__":
    main()
