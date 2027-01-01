# SPDX-License-Identifier: Apache-2.0
"""Translate paired integer records to closed run_word equalities. No simulator here."""
from pathlib import Path
import re
import sys


def rows(path):
    result = []
    for line, raw in enumerate(path.read_text(encoding="ascii").splitlines(), 1):
        fields = raw.split()
        if (len(fields) != 15 or not re.fullmatch(r"[a-z][a-z0-9]*", fields[0])
                or not all(re.fullmatch(r"[0-9]{1,20}", x) for x in fields[1:])):
            raise SystemExit(f"{path}:{line} malformed row")
        word, *state = map(int, fields[1:])
        if word >= 2**32 or max(state) >= 2**64 or state[8] >= 16:
            raise SystemExit(f"{path}:{line} field out of range")
        result.append((fields[0], word, tuple(state)))
    return result


def generate(before, after):
    if not before or len(before) != len(after) or len(set(before)) != len(before):
        raise SystemExit("need nonempty paired rows with distinct inputs")
    names = {}
    for i, ((name, word, s), (label, opcode, t)) in enumerate(zip(before, after), 1):
        if (name, word) != (label, opcode) or names.setdefault(name, word) != word:
            raise SystemExit(f"row {i} inconsistent name or word")
        if s[5] + 31 >= 2**64:
            raise SystemExit(f"row {i} memory window overflows")
        case = f"case_{i:03d}_{name}"
        print(f"\npub {case} :")
        print(f"    observed {s[5]} (run_word {word} (start {' '.join(map(str, s))}))")
        print(f"    ≡ some [ {', '.join(map(str, t))} ]")
        print("unfolding A64.Base.load A64.Base.stored A64.Insn.Atomic.first")
        print(f"{case} = refl")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: model.py BEFORE AFTER")
    generate(rows(Path(sys.argv[1])), rows(Path(sys.argv[2])))
