#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble the four word lists from Lower.antt and run them on AArch64 Linux."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys

here = Path(__file__).resolve().parent
proof = (here / "src/Lower.antt").read_text()
out = Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True, parents=True)
parts = []
for name, count in (("cas", 2), ("service", 3), ("load", 1), ("store", 1)):
    claim, = re.findall(r"^pub "+name+r"_words : .+≡ (.*)$", proof, re.M)
    words = re.findall(r"word (0x[0-9A-F]{8})", claim)
    if len(words) != count:
        raise ValueError(name)
    print(name, *words)
    parts.append('#define '+name.upper()+' "' + "".join(f".inst {w}\\n" for w in words)+'"')
src = "\n".join(parts)+"\n"+(here / "words.c").read_text()
binary = out / "words"
subprocess.run(["gcc", "-static", "-march=armv8.1-a", "-O2", "-Wall", "-Wextra", "-Werror",
                "-Wl,-z,max-page-size=65536", "-o", binary, "-xc", "-"], input=src, text=True, check=True)
print("sha256", hashlib.sha256(binary.read_bytes()).hexdigest())
(out / "run.sh").write_text("set -eu\nuname -srm\nsha256sum words\n./words\n")
