#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the Linux system call numbers of the ARM64 port with the pinned kernel headers.

usage: check.py [--list] [--root DIR]

headers.tsv has the numbers of the headers. Fails if a number differs, and names each one that does.
With --list, also print each direct mapping and each legacy adapter.
"""
import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
HEADERS = "arm64-evidence/syscalls/headers.tsv"
BACKEND = "rattle/compiler/backend/aarch64/"
ROWS = BACKEND + "runtime/src/calls.rt"
X86_ROWS = "rattle/compiler/backend/runtime/src/calls.rt"
CONSTANTS = BACKEND + "runtime/src/linux.rt"
LABELS = [BACKEND + f"runtime/src/{name}.rt" for name in ("flags", "stat", "events", "times")]
FORMS = BACKEND + "runtime/src/forms.rt"
STAGE0 = "rattle/bootstrap/backend-aarch64/src/Runtime/Numbers.antt"
STAGE0_RUNTIME = "rattle/bootstrap/backend-aarch64/src/Runtime.antt"
PAIRS = BACKEND + "proofs/refinement/linux/specs/CallNumbers.antt"
X86_MODEL = "x86-model/x86-user/antt/X86User/Abi/Sysno.antt"
MODEL = BACKEND + "model/a64-linux/user/Abi/Sysno.antt.patch"
NEWER = BACKEND + "model/tests/abi/newer.txt"

# The calls of x86-64 that AArch64 lacks and programs may make, each with the call that
# `runtime/src/calls.rt` says stands in for it.
STANDS_IN = {
    "open": "openat", "stat": "newfstatat", "lstat": "newfstatat", "access": "faccessat",
    "readlink": "readlinkat", "getdents": "getdents64", "rename": "renameat", "unlink": "unlinkat",
    "mkdir": "mkdirat", "rmdir": "unlinkat", "link": "linkat", "symlink": "symlinkat",
    "mknod": "mknodat", "chmod": "fchmodat", "chown": "fchownat", "lchown": "fchownat",
    "utime": "utimensat", "utimes": "utimensat", "futimesat": "utimensat", "dup2": "dup3",
    "pipe": "pipe2", "eventfd": "eventfd2", "epoll_create": "epoll_create1",
    "inotify_init": "inotify_init1", "epoll_wait": "epoll_pwait", "time": "clock_gettime",
    "getpgrp": "getpgid", "poll": "ppoll", "select": "pselect6",
}
# The calls that the first compiler's own routines make, in the order of `Runtime.antt`.
STAGE0_CALLS = """sysinfo getrlimit rt_sigprocmask munmap mmap mmap munmap clone exit munmap munmap mremap
    futex sched_yield futex pwritev2 rt_sigaction exit_group""".split()


class Headers:
    def __init__(self, text):
        rows = [line.split("\t") for line in text.splitlines() if not line.startswith("#")]
        if rows[0] != ["call", "x86-64", "arm64"]:
            raise ValueError(f"{HEADERS} has other columns")
        self.x86 = {name: int(x86) for name, x86, _ in rows[1:] if x86 != "-"}
        self.arm64 = {name: int(arm64) for name, _, arm64 in rows[1:] if arm64 != "-"}
        self.x86_name = {number: name for name, number in self.x86.items()}

    def call_of(self, row):
        """The call that a row makes: `fcntl_getfd` is `fcntl`, and `quotactl_fd_get_user` is `quotactl_fd`."""
        words = row.split("_")
        for end in range(len(words), 0, -1):
            if "_".join(words[:end]) in self.x86:
                return "_".join(words[:end])
        raise ValueError(f"{row} is no call of the headers")


def between(text, start, end):
    """The text after the only `start`, up to the next `end`."""
    if text.count(start) != 1:
        raise ValueError(f"{start!r} is there {text.count(start)} times, not once")
    return text.split(start)[1].split(end)[0]


def entries(text, pattern, comment):
    """Every entry of a list, which has nothing else but commas and comments."""
    text = re.sub(comment + ".*", "", text)
    rest = re.sub(pattern, "", text)
    if rest.strip(" ,\n"):
        raise ValueError(f"unread text in a list: {rest.strip()[:80]!r}")
    found = re.findall(pattern, text)
    if not found:
        raise ValueError("an empty list")
    return found


def differ(what, call, number, wanted):
    return [] if number == wanted else [f"{what}: {number}, and the headers have {wanted} for {call}"]


def x86_rows(text):
    rows = entries(between(text, "CALLS: &[(&str, u16, u8)] = &[", "\n];"), r'\("(\w+)", (\d+), \d+\)', "//")
    return {name: int(number) for name, number in rows}


def runtime(text, x86_text, headers):
    """The production runtime: problems, direct mappings and legacy adapters."""
    rows = entries(between(text, "CALLS: &[(&str, u16, u8, u8)] = &[", "\n];"),
                   r'\("(\w+)", (\d+), \d+, ([A-Z0-9_]+)\)', "//")
    x86 = x86_rows(x86_text)
    names = [name for name, _, _ in rows]
    problems, direct, legacy = [], [], []
    if sorted(names) != sorted(x86):
        raise ValueError(f"rows of one table alone, or twice: {sorted(set(names) ^ set(x86))}")
    for name, number, form in rows:
        call = headers.call_of(name)
        problems += differ(f"x86-64 row {name}", call, x86[name], headers.x86[call])
        if call in headers.arm64:
            problems += differ(f"row {name}", call, int(number), headers.arm64[call])
            direct.append((name, call, headers.x86[call], int(number), form))
        else:
            stand_in = STANDS_IN.get(call)
            problems += differ(f"legacy row {name}", stand_in, int(number), headers.arm64.get(stand_in))
            legacy.append((name, stand_in, headers.x86[call], int(number), form))
    unused = set(STANDS_IN) - {name for name, *_ in legacy}
    if unused:
        problems.append(f"no legacy rows: {sorted(unused)}")
    return problems, direct, legacy


def constants(text, headers):
    found = re.findall(r"\bconst SYS_(\w+): u16 = (\d+);", text)
    if len(found) != len(re.findall(r"\bconst SYS_", text)) or not found:
        raise ValueError("a constant that is not read")
    problems = []
    for name, number in found:
        problems += differ(f"SYS_{name}", name.lower(), int(number), headers.arm64.get(name.lower()))
    return problems, len(found)


def labels(texts, forms, headers):
    """The x86-64 numbers that the translated calls carry in their `svc`, for the proofs."""
    found = [pair for text in texts for pair in re.findall(r"\bconst (\w+)_ROW: u16 = (\d+);", text)]
    if len(found) != sum(len(re.findall(r"\bconst \w+_ROW\b", text)) for text in texts) or not found:
        raise ValueError("a label that is not read")
    chain = between(forms, "fn label_of(form: u8) -> u16", "\n}\n").split("\n{\n")[1]
    pattern = r"if form == (\w+) \{\s*(\d+)\s*\} else "
    named, last = re.findall(pattern, chain), re.fullmatch(r"\s*\{\s*(\d+)\s*\}\s*", re.sub(pattern, "", chain))
    if not named or not last:
        raise ValueError("label_of is not a chain of forms")
    # The form that is left is that of `getpgrp`.
    found += named + [("GETPGRP", last[1])]
    problems = []
    for name, number in found:
        call = headers.call_of(name.lower())
        problems += differ(f"label {name}", call, int(number), headers.x86[call])
    return problems, len(found)


def tree(text):
    """A term of `cond`, `ltb`, `eqb`, `some` and `none` as nested lists."""
    stack = [[]]
    for token in re.findall(r"[()]|\w+", text):
        if token == "(":
            stack.append([])
        elif token == ")":
            term = stack.pop()
            stack[-1].append(term)
        else:
            stack[-1].append(token)
    if len(stack) != 1:
        raise ValueError("brackets that do not match")
    return stack[0]


def value(term, n):
    """What the term gives for the number `n`."""
    while term[0] == "cond" and len(term) == 4:
        (test, _, bound), yes, no = term[1:]
        holds = {"ltb": n < int(bound), "eqb": n == int(bound)}[test]
        term = yes if holds else no
        term = [term] if isinstance(term, str) else term
    if term == ["none"]:
        return None
    if term[0] != "some" or len(term) != 2:
        raise ValueError(f"unread term {term}")
    return int(term[1])


def stage0(text, x86_text, headers):
    """The first compiler's table, which is evaluated at every number below 512."""
    body = between(text, "\na64_number n =\n", "\n\n")
    term = tree(body)
    allowed = set(x86_rows(x86_text).values())
    problems, count = [], 0
    for n in range(512):
        number, call = value(term, n), headers.x86_name.get(n)
        if number is not None or n in allowed:
            problems += differ(f"x86-64 call {n}", call, number, headers.arm64.get(call))
            count += number is not None
    if count != body.count("some"):
        problems.append(f"{body.count('some')} entries, of which {count} are reached")
    return problems, count


def stage0_runtime(text, headers):
    found = [int(number) for number in re.findall(r"\bcalls (\d+)\b", text)]
    if len(found) != len(STAGE0_CALLS):
        raise ValueError(f"{len(found)} calls, not {len(STAGE0_CALLS)}")
    problems = []
    for at, (call, number) in enumerate(zip(STAGE0_CALLS, found), 1):
        problems += differ(f"call {at}", call, number, headers.arm64[call])
    return problems, len(found)


def pairs(text, headers):
    """The pairs of an AArch64 and an x86-64 number by which the proofs name a call."""
    problems, count = [], 0
    for name in ("common_numbers", "numbers"):
        for arm64, x86 in entries(between(text, f"\n{name} = [", "\n]"), r"\((\d+), (\d+)\)", "--"):
            call = headers.x86_name.get(int(x86))
            problems += differ(f"{name}, x86-64 call {x86}", call, int(arm64), headers.arm64.get(call))
            count += 1
    return problems, count


def model(base, patch, headers):
    """The names that the model of Linux gives to numbers: the x86-64 model's, as the patch changes them."""
    row = r"^{}  \((\d+), (\w+)\),$"
    table = re.findall(row.format(""), between(base, "\nnumbers = [\n", "\n]"), re.M)
    x86 = [(int(number), name) for number, name in table]
    removed = [(int(number), name) for number, name in re.findall(row.format("-"), patch, re.M)]
    added = [(int(number), name) for number, name in re.findall(row.format(r"\+"), patch, re.M)]
    if not added:
        raise ValueError("the patch adds no numbers")
    problems = [f"the patch removes {row}, which the x86-64 model lacks" for row in removed if row not in x86]
    count = absent = 0
    for number, name in x86:
        call = name.rstrip("_")
        problems += differ(f"x86-64 model, {name}", call, number, headers.x86.get(call))
    for number, name in [row for row in x86 if row not in removed] + added:
        call = name.rstrip("_")
        # A call that AArch64 lacks has a number that no call can carry.
        if number >= 2 ** 32:
            absent += 1
            if call in headers.arm64 or call not in headers.x86:
                problems.append(f"model, {name}: listed as absent, and the headers have {headers.arm64.get(call)}")
        else:
            problems += differ(f"model, {name}", call, number, headers.arm64.get(call))
            count += 1
    return problems, count, len(x86), absent


def newer(text, headers):
    found = entries(text, r"(?m)^(\w+) (\d+)$", "#")
    problems = []
    for name, number in found:
        problems += differ(name, name, int(number), headers.arm64.get(name))
    return problems, len(found)


def compare(read):
    """Every problem, the lines of the summary, the direct mappings and the legacy adapters."""
    headers = Headers(read(HEADERS))
    problems, summary = [], []

    def add(path, found, line):
        problems.extend(f"{path}: {problem}" for problem in found)
        summary.append(line)

    found, direct, legacy = runtime(read(ROWS), read(X86_ROWS), headers)
    plain = sum(form in ("PLAIN", "CLOCK_GETTIME") for *_, form in direct)
    calls = len({call for _, call, *_ in direct})
    add(ROWS, found, f"{len(direct)} direct rows of the runtime, of {calls} calls: {plain} pass their arguments on, "
                     f"{len(direct) - plain} also convert a flag or a structure")
    summary.append(f"{len(legacy)} legacy adapters of the runtime, each with the number of the call that stands in")
    found, count = constants(read(CONSTANTS), headers)
    add(CONSTANTS, found, f"{count} constants of the runtime's own calls")
    found, count = labels([read(path) for path in LABELS], read(FORMS), headers)
    add("labels of translated calls", found, f"{count} x86-64 labels of translated calls")
    found, count = stage0(read(STAGE0), read(X86_ROWS), headers)
    add(STAGE0, found, f"{count} numbers of the first compiler's table")
    found, count = stage0_runtime(read(STAGE0_RUNTIME), headers)
    add(STAGE0_RUNTIME, found, f"{count} calls of the first compiler's own routines")
    found, count = pairs(read(PAIRS), headers)
    add(PAIRS, found, f"{count} pairs of numbers in the proofs")
    found, count, x86, absent = model(read(X86_MODEL), read(MODEL), headers)
    add(MODEL, found, f"{count} numbers of the ARM64 Linux model, {absent} calls it says are absent, "
                      f"and {x86} numbers of the x86-64 model")
    found, count = newer(read(NEWER), headers)
    add(NEWER, found, f"{count} numbers of the model's list of newer calls")
    return problems, summary, direct, legacy


def table(title, rows):
    print(f"\n{title}\nrow\tARM64 call\tx86-64\tarm64\tform")
    for row in rows:
        print(*row, sep="\t")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT, help="another copy of the repository")
    args = parser.parse_args()
    problems, summary, direct, legacy = compare(lambda path: (args.root / path).read_text(encoding="utf-8"))
    if problems:
        sys.exit("\n".join(["System call numbers differ from the Linux 7.0 headers:", *problems]))
    print("System call numbers match the Linux 7.0 headers:")
    print(*(f"  {line}" for line in summary), sep="\n")
    if args.list:
        table("Direct mappings", direct)
        table("Legacy adapters", legacy)


if __name__ == "__main__":
    main()
