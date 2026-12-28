#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The table is what its sources give, and changes to them or to it are found. Apple Silicon.

  python3 -B macos/host/test_table.py
"""
from pathlib import Path
import platform
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
import table

SHIM = table.ROOT / table.SHIM
# (file, the text to change, its replacement, what must be said)
PLANTS = [("shim.c", "    case 124: sched_yield(); r = 0; break;\n",
           "    case 124: sched_yield(); r = 0; break;\n    case 131: r = 0; break;\n", "number 131: the shim has a case and the table no row"),
          ("shim.c", "    case 124: sched_yield(); r = 0; break;\n", "", "number 124: the table has a row and the shim no case"),
          ("fs.h", "rat_fs_result(flock(fd, (int)x[1]))", "rat_fs_result(flock(fd, (int)x[2]))", "number 32, how the shim passes"),
          ("fs.h", "case 46: return rat_fs_result(ftruncate(fd, (off_t)x[1]));",
           "case 46: return rat_fs_result(ftruncate(dup(fd), (off_t)x[1]));", "number 46, descriptor effect"),
          ("fs.h", "case 45: return rat_fs_result(truncate((const char *)x[0], (off_t)x[1]));",
           "case 45: return truncate((const char *)x[0], (off_t)x[1]);", "number 45, errors"),
          ("fs.h", "case 49: return rat_fs_result(chdir(", "case 49: return rat_fs_result(rmdir(", "number 49, Darwin functions")]
PROGRAMS = [("use std::os::linux;\nfn main() { linux::tee(0, 0, 0, 0); }\n", "main.rt:2: `tee` is a Linux-only call"),
            ("use std::os::linux::{self as host, close};\nfn main() { host::fchownat; }\n", "`fchownat` is a Linux-only call"),
            ('#[system_call = "frobnicate"]\nunsafe fn f() -> isize;\n', "`frobnicate` is not a call of the Mac table"),
            ("use std::os::linux::*;\n", "imports every call")]


def main():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        sys.exit("needs an Apple Silicon Mac")
    saved = table.TABLE.read_text()
    found = table.differences(saved, table.derive())
    if found:
        sys.exit("\n".join(found))
    print("the table is as its sources give it")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for number, (name, old, new, said) in enumerate(PLANTS):
            copy = tmp / f"plant{number}"
            shutil.copytree(SHIM, copy)
            text = (copy / name).read_text()
            assert text.count(old) == 1, f"the plant's line is not in {name}: {old}"
            (copy / name).write_text(text.replace(old, new))
            found = table.differences(saved, table.derive(copy))
            hit = [line for line in found if line.startswith(said)]
            if not hit:
                sys.exit(f"planted in {name}, not found: {said}\n{found}")
            print(f"planted, found: {hit[0][:100]}")
        for number, (program, said) in enumerate(PROGRAMS):
            source = tmp / f"program{number}" / "main.rt"
            source.parent.mkdir()
            source.write_text(program)
            found = table.refused(source)
            if not any(said in line for line in found):
                sys.exit(f"not refused: {program}{found}")
            print(f"refused: {found[0]}")
        source = tmp / "inside.rt"
        source.write_text("use std::os::linux;\n// linux::tee\nfn main() { linux::close; linux::write; }\n")
        if table.refused(source):
            sys.exit(f"refused a program inside the table: {table.refused(source)}")
    print("accepted: a program inside the table")


if __name__ == "__main__":
    main()
