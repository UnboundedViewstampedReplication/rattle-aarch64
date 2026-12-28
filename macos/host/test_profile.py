#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The theorems of the supported Mac profile hold, and an altered permission, argument or descriptor effect of the
logic breaks them.

  python3 -B macos/host/test_profile.py ANTT
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import profile as mac_profile
import table

FOLDER = mac_profile.PROFILE.parents[1]
# What is altered: (file of rattle/logic, text, replacement, the theorem that must be refused)
PLANTS = [("linux/signatures/src/Signatures.antt", '("getsockopt_type", has_room 3),', '("getsockopt_type", has_room 4),',
           "getsockopt_type_permission"),
          ("linux/signatures/src/Shapes.antt", '("close", λ test. returns_number [ takes_u32 ]',
           '("close", λ test. returns_number [ takes_usize ]', "close_arguments"),
          ("linux/descriptors/src/Table.antt", 'replaces_one = is_among [ "dup2", "dup3" ]',
           'replaces_one = is_among [ "dup2" ]', "dup3_model")]


def check(antt, rattle):
    done = subprocess.run([antt, "check", "src/Lib.antt"],
                          cwd=rattle / FOLDER.relative_to(table.ROOT / "rattle"), capture_output=True, text=True,
                          timeout=1800)
    return done.returncode, done.stdout + done.stderr


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    antt = Path(sys.argv[1]).resolve(strict=True)
    if mac_profile.main():
        sys.exit(1)
    status, said = check(antt, table.ROOT / "rattle")
    if status:
        sys.exit(said)
    print("the profile's theorems hold")
    with tempfile.TemporaryDirectory() as tmp:
        for number, (name, old, new, theorem) in enumerate(PLANTS):
            copy = Path(tmp) / f"plant{number}"
            rattle = copy / "rattle"
            # The logic's files link into the third_party folders, and rattle/antt's folders into antt.
            for part in ("rattle/logic", "rattle/third_party", "antt/lib", "antt/port", "antt/third_party", str(FOLDER.relative_to(table.ROOT))):
                shutil.copytree(table.ROOT / part, copy / part, symlinks=True)
            (rattle / "antt").mkdir()
            for part in ("lib", "port"):
                (rattle / "antt" / part).symlink_to(f"../../antt/{part}")
            path = rattle / "logic" / name
            text = path.read_text()
            assert text.count(old) == 1, f"the plant's line is not in {name}: {old}"
            path.write_text(text.replace(old, new))
            status, said = check(antt, rattle)
            refusals = [line for line in said.splitlines() if "TypeMismatch: in `" in line]
            if not status or not any(f"in `{theorem}`" in line for line in refusals):
                sys.exit(f"planted in {name}, {theorem} was not refused:\n{said}")
            print(f"planted in {Path(name).name}, refused: {theorem} ({len(refusals)} refusals)")


if __name__ == "__main__":
    main()
