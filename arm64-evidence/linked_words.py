#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compares the instruction words that proofs write out with those of a program built now.

  linked_words.py PREFIX    PREFIX is an installed Mac bootstrap compiler
  linked_words.py --list    only the inventory, on any system

A lemma about some words stays accepted when the compiler or the runtime starts to
write others. So each declaration with three or more instruction words, in the .antt
files of FOLDERS, needs a row in linked_words.tsv: its file and name, and one of

  linked SOURCE    they are in the program built from SOURCE. `SOURCE first N`
                   compares the first N words of the longest list
  recorded SCRIPT  they were read from a file, and SCRIPT compares them with it
  given PAGE       no script compares them, and PAGE says where they come from
  other PAGE       they are no code in a row: opcodes, or words before linking

A row that matches nothing is refused too. Only words written as numbers count, not
lists of the assembler's instructions, which have an encoding only after `encode`.

What the linker fills in is a hole: the distance of a `b`, `bl` or `adrp`, the field
that a declaration adds to a word, and a word for which it has no number."""
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FOLDERS = ("arm64-evidence", "macos", "rattle/compiler/backend/aarch64")
KINDS = ("linked", "recorded", "given", "other")
HEAD = re.compile(r"(?:(?:pub|abbrev|unfoldable|opaque|record|data|private|mod)\s+)*([^\s:(]+)")
NUMBER = re.compile(r"(?<![\w.])(0x[0-9A-Fa-f_]+|\d[\d_]*)(?![\w.])")
# The bits that stay when the linker fills in a field.
FIXED = {"Page21": 0x9F00001F, "Low12": 0xFFC003FF, "Branch26": 0xFC000000}


def declarations(text):
    """Each name with the text of its signature and its definition."""
    found = {}
    name = None
    for line in text.splitlines():
        code = line.split("--", 1)[0].rstrip()
        if code and not code[0].isspace() and not code.startswith(("unfolding ", "from ", "}", ")", "]")):
            name = HEAD.match(code)[1]
        if name and code:
            found[name] = found.get(name, "") + code + "\n"
    return found


def words(code):
    numbers = (int(n, 16 if n.startswith("0x") else 10) for n in NUMBER.findall(code))
    return [n for n in numbers if 2 ** 25 <= n < 2 ** 32]


def entries(code):
    """The longest list of words in the text: `[ w, w, .. ]`, `w ∷ w ∷ ..` or `word w ++ word w ..`."""
    flat = re.sub(r"\s+", " ", code)
    lists = [body.split(",") for body in re.findall(r"\[([^\[\]]*)\]", flat)]
    lists += [part.split(sign) for part in re.split(r"[=≡,\[\]]", flat) for sign in ("∷", "++")]
    return max(lists, key=lambda entry: sum(map(bool, map(words, entry))), default=[])


OFFSET = re.compile(r"\b(?:at|start|pc)(?: \+ (\d+))?\)*\s*\(?(0x[0-9A-Fa-f]{8})\b")


def inventory(files):
    """Every declaration with a sequence of at least three instruction words, by file and name."""
    return {(path, name): code for path, text in files.items() for name, code in declarations(text).items()
            if sum(map(bool, map(words, entries(code)))) >= 3
            or len({int(at or 0) for at, _ in OFFSET.findall(code)}) >= 3}


def mask(word):
    """The bits of a word that no relocation fills in."""
    if word >> 26 in (0b000101, 0b100101):
        return FIXED["Branch26"]
    if word & 0x9F000000 == 0x90000000:
        return FIXED["Page21"]
    return 0xFFFFFFFF


def pattern(code, first=None):
    """The words in their order, each as a number and the bits of it that are fixed. A hole is (0, 0)."""
    placed = {}
    for line in code.splitlines():
        for at, word in OFFSET.findall(line):
            field = re.search(r"field_value (\w+)", line)
            word = int(word, 16)
            placed[int(at or 0)] = (word, FIXED[field[1]] if field else mask(word))
    if len(placed) >= 3:
        last = max([*placed, *(int(n) for n in re.findall(r"\bat \+ (\d+)\)", code))])
        found = [placed.get(at, (0, 0)) for at in range(0, last + 4, 4)]
    else:
        found = [(w[0], mask(w[0])) if (w := words(entry)) else (0, 0) for entry in entries(code)]
    return found[:first]


def table(text):
    rows = [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]
    for row in rows:
        if len(row) != 4 or row[2] not in KINDS:
            raise ValueError(f"not a row of the table: {row}")
    return rows


def source_of(row):
    """The file that a row names, and how many of the words to compare."""
    source, _, first = row[3].partition(" first ")
    return source, int(first) if first else None


def placed(found, rows):
    """The row of each declaration, and what is wrong with the table."""
    wrong, where = [], {}
    used = Counter()
    for path, name in found:
        mine = [i for i, row in enumerate(rows) if fnmatchcase(path, row[0]) and fnmatchcase(name, row[1])]
        used.update(mine)
        if len(mine) != 1:
            wrong.append(f"{path}: {name} is in {len(mine)} rows of the table")
        else:
            where[path, name] = rows[mine[0]]
    wrong += [f"{row[0]}: {row[1]} has no such declaration" for i, row in enumerate(rows) if not used[i]]
    wrong += [f"{row[3]} is missing" for row in rows if not (ROOT / source_of(row)[0]).is_file()]
    return where, wrong


def section(program):
    """The address and the words of the linked code in a Mach-O file."""
    listing = subprocess.check_output(["/usr/bin/xcrun", "otool", "-l", str(program)], text=True)
    address, size, offset = re.search(r"sectname __text\n\s+segname __RTEXT\n\s+addr (\w+)\n\s+size (\w+)"
                                      r"\n\s+offset (\d+)", listing).groups()
    data = Path(program).read_bytes()[int(offset):int(offset) + int(size, 16)]
    return int(address, 16), [int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data) - 3, 4)]


def places(code, wanted):
    """The indices at which the code has the pattern."""
    return [i for i in range(len(code) - len(wanted) + 1)
            if all(code[i + k] & bits == word & bits for k, (word, bits) in enumerate(wanted))]


def compare(where, found, built):
    """What was found for each linked declaration, and what is missing."""
    lines, wrong = [], []
    for (path, name), row in where.items():
        if row[2] != "linked":
            continue
        source, first = source_of(row)
        address, code = built[source]
        wanted = pattern(found[path, name], first)
        hits = places(code, wanted)
        holes = [f"+{4 * k}" for k, (_, bits) in enumerate(wanted) if bits != 0xFFFFFFFF]
        text = f"{path}: {name}, {len(wanted)} words, relocated or unnamed {' '.join(holes) or 'none'}"
        if hits:
            lines.append(f"{text}, {len(hits)} times in {source}, first at {address + 4 * hits[0]:#x}")
        else:
            wrong.append(f"{text}, not in the program built from {source}")
    return lines, wrong


def controls(found, rows, where, built):
    """An unlisted declaration and each altered fixed word have to be refused."""
    planted = {**found, ("macos/new.antt", "words"): "words = [ 0xD503201F, 0xD503201F, 0xD65F03C0 ]"}
    if not placed(planted, rows)[1]:
        raise SystemExit("an unlisted declaration was accepted")
    count = 0
    for key, row in where.items():
        if row[2] != "linked":
            continue
        source, first = source_of(row)
        code = built[source][1]
        wanted = pattern(found[key], first)
        for k, (word, bits) in enumerate(wanted):
            if not bits:
                continue
            changed = [*wanted[:k], (word ^ (bits & -bits) << 1, bits), *wanted[k + 1:]]
            if places(code, changed):
                raise SystemExit(f"{key[1]} was accepted with word {k} altered")
            count += 1
    print(f"refused: an unlisted declaration and {count} altered words")


def main():
    names = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z", *FOLDERS], text=True).split("\0")
    found = inventory({n: (ROOT / n).read_text(encoding="utf-8") for n in names if n.endswith(".antt")})
    rows = table((HERE / "linked_words.tsv").read_text(encoding="utf-8"))
    where, wrong = placed(found, rows)
    kinds = Counter(row[2] for row in where.values())
    print(f"{len(found)} declarations:", ", ".join(f"{kinds[k]} {k}" for k in KINDS))
    if wrong:
        raise SystemExit("\n".join(wrong))
    if sys.argv[1:] == ["--list"]:
        return
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    with tempfile.TemporaryDirectory() as work:
        built = {}
        for source in sorted({source_of(row)[0] for row in rows if row[2] == "linked"}):
            program = Path(work) / Path(source).stem
            subprocess.run([sys.executable, "-B", str(ROOT / "macos/bootstrap/build.py"), sys.argv[1],
                            str(ROOT / source), "-o", str(program)], check=True)
            built[source] = section(program)
    lines, wrong = compare(where, found, built)
    print("\n".join(lines))
    if wrong:
        raise SystemExit("\n".join(wrong))
    controls(found, rows, where, built)
    print("PASS")


if __name__ == "__main__":
    main()
