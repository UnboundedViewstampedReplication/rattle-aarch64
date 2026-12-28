#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The table of the calls that the Mac runtime answers, and the check of a program against it.

  python3 -B macos/host/table.py            check table.tsv against its sources (Apple Silicon)
  python3 -B macos/host/table.py --write    write it again
  python3 -B macos/host/table.py PROGRAM    refuse a .rt or .crates program that names another call
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import cross

TABLE = HERE / "table.tsv"
SHIM = "rattle/compiler/backend/aarch64/macos"
CALLS = "macos/observe/calls.tsv"
NUMBERS = "rattle/compiler/backend/aarch64/runtime/src/calls.rt"
TRUSTED = "rattle/compiler/backend/aarch64/proofs/refinement/macrun/specs/Trusted.antt"
COLUMNS = ["number", "library wrappers (Mac state)", "Darwin functions", "how the shim passes the arguments and result",
           "descriptor effect", "errors", "Mac proof chain moves"]
# What the code of a number can do to descriptors, by what it can reach.
EFFECTS = {"opens": {"open", "openat", "socket", "socketpair", "accept", "pipe", "pipe2", "kqueue", "fdopendir"},
           "copies": {"dup", "dup2", "dup3", "rat_duplicate"}, "closes": {"close", "closedir"}}
# Not calls of the system.
QUIET = re.compile(r"^(__.*|mem(cpy|set|move|cmp)|bzero|str(len|cpy|cmp|ncmp)|stpcpy)$")


def uncommented(text):
    return re.sub(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', lambda m: m[1] or " ", text, flags=re.S)


def function(sources, name):
    """The body of the shim's function of this name."""
    for text in sources:
        found = re.search(rf"^[\w \*]*\b{name}\([^)]*\) \{{\n(.*?)^\}}", text, re.M | re.S)
        if found:
            return found[1]
    raise ValueError(f"the shim has no function {name}")


def cases(body):
    """{label: the statements it leads to} of the function's switch."""
    found, labels, lines = {}, [], []
    for line in body.splitlines() + ["    default:"]:
        starts = re.match(r"    (case |default:)", line)
        if starts:
            if labels and any(part.strip() for part in lines):
                for label in labels:
                    found[label] = " ".join(" ".join(lines).split())
                labels, lines = [], []
            labels += re.findall(r"case (\w+):", line)
            lines.append(re.sub(r"^\s*((case \w+|default):\s*)+", "", line))
        elif labels:
            lines.append(line)
    return found


def statements(sources, number):
    """The source text that handles the number: the gate's case, followed into its dispatcher."""
    text = cases(function(sources, "rat_linux_call"))[number]
    into = re.fullmatch(r"r = (rat_\w+_call)\(x\); break;", text)
    if into:
        body = function(sources, into[1])
        inner = cases(body).get(number) if "switch (x[8])" in body else None
        text = f"{into[1]}: {inner or ' '.join(body.split())}"
    return text


def reached(folder, shim, number):
    """The functions, the shim's and the system's, that the code for this number can reach."""
    out = folder / f"{number}.s"
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-O2", "-fno-inline", "-std=gnu11",
                    "-w", "-S", f"-DRAT_NUMBER={number}", shim, "-o", out], check=True)
    calls, at = {}, None
    for line in out.read_text().splitlines():
        label = re.match(r"(_[\w.]+):", line)
        if label:
            at = label[1]
            calls[at] = set()
        elif at:
            target = re.match(r"\s+(?:bl|b)\s+(_[\w.]+)", line)
            local = re.match(r"\s+adrp\s+\w+, (_[\w.]+)@PAGE", line)
            if target:
                calls[at].add(target[1])
            elif local:
                calls[at].add("&" + local[1])
    seen, waiting = set(), ["_rat_linux_call"]
    while waiting:
        name = waiting.pop()
        if name in seen:
            continue
        seen.add(name)
        for target in calls.get(name, ()):
            address = target.startswith("&")
            target = target.lstrip("&")
            if not address or target in calls:  # an address counts when it is a function of the shim's
                waiting.append(target)
    seen.discard("_rat_linux_call")
    own = {n[1:].split(".")[0] for n in seen if n in calls}
    system = {n[1:].split("$")[0] for n in seen if n not in calls}
    return own, {n for n in system if not QUIET.match(n)}


def wrappers():
    """{ARM64 number: [(name, Mac state)]} of the library's calls that a Mac program may name."""
    text = (ROOT / NUMBERS).read_text().split("pub const CALLS", 1)[1].split("\n];")[0]
    numbers = {name: n for name, n in re.findall(r'\("(\w+)", (\d+), \d+, \w+\)', text)}
    found = {}
    for line in (ROOT / CALLS).read_text().splitlines()[2:]:
        name, _, state, *_ = line.split("\t")
        if state != "unavailable":
            found.setdefault(numbers[name], []).append((name, state))
    return found


def moved():
    """The names that a Mac proof chain may move: Trusted.antt's plain_calls, and the two with buffers."""
    text = (ROOT / TRUSTED).read_text()
    listed = text.split("\nplain_calls = [", 1)[1].split("]", 1)[0]
    return {**{name: f"plain, {n} arguments" for name, n in re.findall(r'\("(\w+)", (\d+)\)', listed)},
            "read": "is_read", "write": "is_write"}


def derive(shim_folder=None):
    """The rows of the table, from the sources."""
    shim_folder = shim_folder or ROOT / SHIM
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for path in [*shim_folder.glob("*.h"), shim_folder / "shim.c"]:
            (tmp / path.name).write_text(path.read_text().replace("x[8]", "RAT_NUMBER"))
        sources = [uncommented(p.read_text()) for p in [shim_folder / "shim.c", *sorted(shim_folder.glob("*.h"))]]
        gate = (shim_folder / "gate.s").read_text()
        identity = {n: re.search(rf"^{label}:\n\s+bl _(\w+)", gate, re.M)[1]
                    for n, label in re.findall(r"cmp x8, #(\d+)\n\s+b\.eq (L_\w+)", gate)}
        constants = dict(re.findall(r"(RAT_MAC_\w+) = (0x\w+)", (shim_folder / "process.h").read_text()))
        named, chain = wrappers(), moved()
        rows = {}
        labels = cases(function(sources, "rat_linux_call"))
        for label in [*labels, *identity]:
            number = constants.get(label, label)
            if label in identity:
                own, system, text = set(), {identity[label]}, "the gate calls it; the low 32 bits of the answer"
            elif label.isdigit() or label in constants:
                own, system = reached(tmp, tmp / "shim.c", number)
                text = statements(sources, label)
            else:
                continue
            here = own | system
            effect = [word for word, names in EFFECTS.items() if here & names]
            names = named.get(number, [])
            rows[label] = [label, " ".join(f"{n}({s})" for n, s in names) or "-", " ".join(sorted(system)) or "-",
                           text, " ".join(effect) or "none",
                           "linux-error.h" if "fail" in own else "the shim's own numbers, or none",
                           "; ".join(f"{n}: {chain[n]}" for n, _ in names if n in chain) or "-"]
    missing = sorted(set(named) - {constants.get(k, k) for k in rows})
    if missing:
        raise ValueError(f"library calls that the shim has no case for: {missing}")
    lost = sorted(set(chain) - {n for found in named.values() for n, _ in found})
    if lost:
        raise ValueError(f"Trusted.antt moves calls that the table lacks: {lost}")
    return [rows[k] for k in sorted(rows, key=lambda k: int(constants.get(k, k), 0))]


def written(rows):
    return "".join("\t".join(row) + "\n" for row in
                   [["# Written by table.py. Each column is read from the shim or the lists that table.py names."], COLUMNS, *rows])


def differences(saved, rows):
    """What the saved table and the sources disagree on, one line each."""
    old = {line.split("\t")[0]: line.split("\t") for line in saved.splitlines()[2:]}
    new = {row[0]: row for row in rows}
    out = [f"number {n}: the shim has a case and the table no row" for n in new if n not in old]
    out += [f"number {n}: the table has a row and the shim no case" for n in old if n not in new]
    for n in new.keys() & old.keys():
        out += [f"number {n}, {column}: the table says `{a}`, the sources `{b}`"
                for column, a, b in zip(COLUMNS, old[n], new[n]) if a != b]
    return out


def allowed():
    """(every library wrapper, those that the table lists)."""
    every = {line.split("\t")[0] for line in (ROOT / CALLS).read_text().splitlines()[2:]}
    listed = {name for line in TABLE.read_text().splitlines()[2:]
              for name in re.findall(r"(\w+)\(", line.split("\t")[1])}
    return every, listed


def program_files(source):
    """The files of the program: each crate's root and the modules that it declares."""
    waiting = [source.parent / root for _, root, _ in cross.project(source)]
    seen = []
    while waiting:
        path = waiting.pop()
        if path in seen or not path.is_file():
            continue
        seen.append(path)
        folder = path.parent if path.stem in ("lib", "main", "mod") or len(seen) == 1 else path.parent / path.stem
        for name in re.findall(r"\bmod\s+(\w+)\s*;", uncommented(path.read_text(errors="replace"))):
            waiting += [folder / f"{name}.rt", folder / name / "mod.rt", path.parent / f"{name}.rt"]
    return seen


def refused(source):
    """One line for each place where the program names a call that the table does not list."""
    every, listed = allowed()
    out = []
    for path in program_files(Path(source)):
        text = uncommented(path.read_text(errors="replace"))
        modules = {"linux"} | set(re.findall(r"\blinux\s+as\s+(\w+)", text)) \
            | set(re.findall(r"\blinux::\{[^}]*\bself\s+as\s+(\w+)", text))
        found = []
        for module in modules:
            found += [(m.start(1), m[1]) for m in re.finditer(rf"\b{module}::(\w+|\*)", text)]
            for group in re.finditer(rf"\b{module}::\{{([^}}]*)\}}", text):
                found += [(group.start(), word.split()[0]) for word in group[1].split(",") if word.strip()]
        found += [(m.start(1), m[1]) for m in re.finditer(r'#\[system_call\s*=\s*"(\w+)"', text)]
        declared = {m[1] for m in re.finditer(r'#\[system_call\s*=\s*"(\w+)"', text)}
        for at, name in sorted(found):
            line = f"{path.name}:{text.count(chr(10), 0, at) + 1}"
            if name == "*":
                out.append(f"{line}: imports every call of linux; name the calls")
            elif name in every - listed:
                out.append(f"{line}: `{name}` is a Linux-only call: its contract says nothing of a Mac")
            elif name in declared - listed:
                out.append(f"{line}: `{name}` is not a call of the Mac table")
    return out


def main():
    if sys.argv[1:] == ["--write"]:
        TABLE.write_text(written(derive()))
        print(f"wrote {len(TABLE.read_text().splitlines()) - 2} rows")
    elif sys.argv[1:]:
        found = refused(Path(sys.argv[1]).resolve(strict=True))
        print("\n".join(found) or "every call that it names is in the table")
        return 1 if found else 0
    else:
        rows = derive()
        found = differences(TABLE.read_text(), rows)
        print("\n".join(found) or f"{len(rows)} rows as the sources give them")
        return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
