# SPDX-License-Identifier: Apache-2.0
"""Every system call that the library names, and what a program gets for it on each system."""

import re
import subprocess
import tempfile

import common
import empty

LIBRARY = common.ROOT / "rattle/library/std/src/os/linux.rt"
RUNTIME = common.ROOT / "rattle/compiler/backend/aarch64/runtime"
SHIM = common.ROOT / "rattle/compiler/backend/aarch64/macos/shim.c"
TABLE = common.ROOT / "macos/observe/calls.tsv"
# Calls that have to stop a program on a Mac, whatever else changes.
KNOWN = ("fchownat", "gettimeofday", "epoll_create1")


def wrappers():
    """(name, parameter types) of each function of the library that makes a call of its name."""
    text = LIBRARY.read_text()
    head, raw = text.split("\nmod raw {", 1)
    calls = set(re.findall(r'#\[system_call = "(\w+)"\]', raw))
    found = [(name, [p.split(": ", 1)[1] for p in parameters.split(", ") if p])
             for name, parameters in re.findall(
                 r"^pub (?:unsafe )?fn (\w+)(?:<[^>]*>)?\((.*?)\)(?: -> [^\n{]+)?$", head, re.M)
             if name in calls]
    # The rest are the library's own: no program can call them by name.
    private = calls - {name for name, _ in found}
    public = set(re.findall(r"^pub\(crate\) (?:unsafe )?fn (\w+)", head, re.M))
    common.need(private <= public, f"calls with no function: {sorted(private - public)}")
    return found


def rows():
    """The names that the ARM64 runtime has a routine for."""
    text = (RUNTIME / "src/calls.rt").read_text().split("pub const CALLS", 1)[1].split("\n];")[0]
    return set(re.findall(r'\("(\w+)", \d+, \d+, \w+\)', text))


def program(found):
    """A program that makes the one call that its argument numbers, with nothing in its arguments."""
    arms = []
    for i, (name, types) in enumerate(found):
        lines, words = [], []
        for k, kind in enumerate(types):
            if kind.startswith("Option<"):
                words.append("None")
            elif kind.startswith("&"):
                lines.append(f"let mut b{k} = [0u8; 512];")
                words.append(f"&mut b{k}" if kind.startswith("&mut") else f"&b{k}")
            else:
                words.append("0")
        arms.append(f"        {i} => {{ {' '.join(lines)} unsafe {{ linux::{name}({', '.join(words)}) }}; }}")
    return ("use std::os::linux;\n\n#[unconfined]\nfn call(number: u32) {\n    match number {\n"
            + "\n".join(arms) + "\n        _ => {}\n    }\n}\n\n#[unconfined]\nfn main() -> u8 {\n"
            "    let text = std::env::args().nth(1).unwrap();\n"
            "    call(text.parse::<u32>().unwrap());\n    0\n}\n")


def probe(binary, index, folder):
    """The number that the Mac runtime had no answer for, or None."""
    try:
        done = subprocess.run([str(binary), str(index)], cwd=folder, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=5, start_new_session=True)
    except subprocess.TimeoutExpired:
        return None  # the call was answered, and waits
    hit = re.search(rb"Linux system call (\d+) is not answered yet", done.stderr)
    common.need(bool(hit) == (done.returncode == 125), f"call {index}: {done}")
    return int(hit[1]) if hit else None


def restricted():
    """The numbers that the runtime answers only for some arguments."""
    body = SHIM.read_text().split("void rat_linux_call(", 1)[1].split("\n#ifdef RAT_LIBRARY")[0]
    found, cases = set(), []
    for line in body.splitlines():
        if re.match(r"    case \d", line):
            cases = [int(n) for n in re.findall(r"case (\d+):", line)]
        if "goto unknown" in line:
            found.update(cases)
    return found


def named_by(files, names):
    """The names that one of the files calls as `linux::name`."""
    used = set()
    for path in files:
        text = path.read_text(errors="replace")
        used.update(re.findall(r"\blinux::(\w+)\(", text))
        for group in re.findall(r"\blinux::\{([^}]*)\}", text):
            used.update(n.strip() for n in group.split(","))
    return used & names


def lists(found, unanswered, numbers):
    """(name, state on Linux, state on a Mac) of each call."""
    names = {name for name, _ in found}
    tests = sorted((common.ROOT / "rattle/tests").rglob("*.rt"))
    tested = named_by(tests, names)
    failed = set(re.findall(r"^  tests/([\w/]+):", (common.ROOT / "macos/suite/results-m2.txt")
                            .read_text(), re.M)) if (common.ROOT / "macos/suite/results-m2.txt") \
        .exists() else set()
    passing = [p for p in tests
               if not any(p.relative_to(common.ROOT / "rattle/tests").as_posix().startswith(f + "/")
                          for f in failed)]
    mac_tested = named_by(passing, names)
    some = restricted()
    table = []
    for name, _ in found:
        linux = "unavailable" if name not in rows() else \
            "supported" if name in tested else "untested"
        if name in unanswered:
            mac = "unavailable"
        elif numbers.get(name) in some:
            mac = "partial"
        else:
            mac = "supported" if name in mac_tested else "untested"
        table.append((name, linux, mac))
    return table


def users(name):
    """The files of the standard library that make this call, apart from the list of calls."""
    pattern = re.compile(rf"\blinux::{name}\(")
    root = LIBRARY.parents[1]
    return [p.relative_to(root).as_posix() for p in sorted(root.rglob("*.rt"))
            if p != LIBRARY and pattern.search(p.read_text())]


def written(table, unanswered):
    lines = ["# Written by calls.py. A Mac program that makes an unavailable call ends with status 125.",
             "call\tLinux\tMac\tARM64 number that the Mac refused\tstandard library that would stop with it"]
    lines += ["\t".join([name, linux, mac, str(unanswered.get(name, "-")),
                         " ".join(users(name) if mac == "unavailable" else []) or "-"])
              for name, linux, mac in table]
    return "\n".join(lines) + "\n"


def arm_numbers():
    text = (RUNTIME / "src/calls.rt").read_text().split("pub const CALLS", 1)[1].split("\n];")[0]
    return {name: int(n) for name, n in re.findall(r'\("(\w+)", (\d+), \d+, \w+\)', text)}


def check(arguments):
    prefix = common.kit(arguments.kit)
    found = wrappers()
    with common.scratch() as folder:
        source = folder / "calls.rt"
        source.write_text(program(found))
        binary = empty.program(prefix, empty.RUNTIME, folder / "native", source)
        cwd = folder / "run"
        cwd.mkdir()
        unanswered = {}
        for i, (name, _) in enumerate(found):
            number = probe(binary, i, cwd)
            if number is not None:
                unanswered[name] = number
        print(f"{len(found)} calls of the library, {len(unanswered)} stop a Mac program")
        for name in KNOWN:
            common.need(name in unanswered, f"{name} was answered: move it out of KNOWN")
            print(f"known unsupported: {name} ends with status 125, number {unanswered[name]}")
        control = [i for i, (name, _) in enumerate(found) if name == "write"]
        common.need(probe(binary, control[0], cwd) is None, "write was refused")
        print("control: write is answered, so a refusal is not the program's own")
    table = lists(found, unanswered, arm_numbers())
    for column, system in ((1, "Linux"), (2, "Mac")):
        counts = {}
        for row in table:
            counts[row[column]] = counts.get(row[column], 0) + 1
        print(f"{system}: " + ", ".join(f"{counts.get(s, 0)} {s}" for s in
              ("supported", "partial", "unavailable", "untested")))
    text = written(table, unanswered)
    if not TABLE.exists():
        TABLE.write_text(text)
        print(f"wrote {TABLE.name}")
    elif TABLE.read_text() != text:
        with tempfile.NamedTemporaryFile("w", delete=False, prefix="calls-",
                                         suffix=".tsv") as out:
            out.write(text)
        raise common.Failed(f"{TABLE.name} is not what this run found, which is in {out.name}")
