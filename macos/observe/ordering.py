# SPDX-License-Identifier: Apache-2.0
"""The ordered instructions and retry paths of the atomic operations of ordering.rt, read in finished
Linux and Mac files of each generator. `--kit` is a hosted compiler: bin/rattle-host and its library."""

import collections
import os
from pathlib import Path
import struct
import subprocess
import sys

import common

sys.path.insert(0, str(common.ROOT / "macos"))
import cross  # noqa: E402

NOP, BARRIER = 0xD503201F, 0xD5033BBF  # nop, dmb ish
# (mask, value, name); the two high bits of each are the access size.
ORDERED = ((0x3FFFFC00, 0x08DFFC00, "ldar"), (0x3FFFFC00, 0x089FFC00, "stlr"),
           (0x3FE0FC00, 0x08E0FC00, "casal"), (0x3FE0FC00, 0x38E08000, "swpal"),
           (0x3FE0FC00, 0x38E00000, "ldaddal"))
MODES = {"baseline": ["--baseline"], "quick": [], "o3": ["-O3"]}
# What each function of ordering.rt needs, from the operation that its source asks for and the
# generator's rule for it (rattle/compiler/backend/aarch64/LOWERING.md; baseline and O3 in their own
# intrinsic.rt and lower/src/sync.rt). `.b` and `.w` are the widths.
#
# The baseline keeps the library's method as a function, with an arm for each order that it can be given:
# a load has `ldar`, and `dmb ish; ldar` for SeqCst; a store, a swap, an add and a compare-exchange have
# one instruction in each of two arms. Quick and O3 inline the one arm: `ldar`, `stlr` for a release
# store, `ldaddal`, `casal`. A `fetch_and` is a load and a compare-exchange that is tried again.
LOAD = "dmb;ldar{w} ldar{w}"
EXPECTED = {
    "baseline": {"read": LOAD.format(w=".w"), "read_total": LOAD.format(w=".w"),
                 "write": "swpal.w swpal.w", "add": "ldaddal.w ldaddal.w",
                 "mask": LOAD.format(w=".b") + " casal.b casal.b", "change": "casal.w casal.w"},
    **{mode: {"read": "ldar.w", "read_total": "ldar.w", "write": "stlr.w", "add": "ldaddal.w",
              "mask": "ldar.b casal.b", "change": "casal.w"} for mode in ("quick", "o3")},
}
RETRIES = ("mask",)


def linux(path):
    """({address: (size, name)}, {address: word}) of an ELF file."""
    data = Path(path).read_bytes()
    common.need(data[:4] == b"\x7fELF", f"{path}: not an ELF file")
    at = struct.unpack_from("<Q", data, 40)[0]
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, at + 64 * i)
                for i in range(struct.unpack_from("<H", data, 60)[0])]
    symbols = {}
    for section in (s for s in sections if s[1] == 2):
        names = sections[section[6]][4]
        for entry in range(section[4], section[4] + section[5], 24):
            name, _, _, _, value, size = struct.unpack_from("<IBBHQQ", data, entry)
            if size:
                symbols[value] = (size, data[names + name:data.index(b"\0", names + name)].decode())
    words = {}
    at = struct.unpack_from("<Q", data, 32)[0]
    for i in range(struct.unpack_from("<H", data, 56)[0]):
        kind, flags, offset, address, _, length = struct.unpack_from("<IIQQQQ", data, at + 56 * i)
        if kind == 1 and flags & 1:
            for k, word in enumerate(struct.unpack_from(f"<{length // 4}I", data, offset)):
                words[address + 4 * k] = word
    return symbols, words


def mac(path):
    """{address: word} of the program's image in a Mach-O file."""
    data, sections = common.sections(path)
    _, _, address, offset, length = next(s for s in sections if s[:2] == ("__RTEXT", "__text"))[:5]
    return {address + 4 * k: w for k, w in enumerate(struct.unpack_from(f"<{length // 4}I", data, offset))}


def target(word, at):
    """Where a branch that may fall through, or `b`, goes; None for any other word."""
    for mask, value, low, bits in ((0x7C000000, 0x14000000, 0, 26), (0xFF000000, 0x54000000, 5, 19),
                                   (0x7E000000, 0x34000000, 5, 19), (0x7E000000, 0x36000000, 5, 14)):
        if word & mask == value and not (bits == 26 and word >> 31):
            distance = word >> low & (1 << bits) - 1
            return at + 4 * (distance - (distance >> bits - 1 << bits))
    return None


def called(word, at):
    if word >> 26 == 0x25:  # bl
        distance = word & 0x3FFFFFF
        return at + 4 * (distance - (distance >> 25 << 26))
    return None


def reached(symbols, words, start):
    """The function and the atomic methods of the library that it calls, however far."""
    found = [start]
    for function in found:
        for at in range(function, function + symbols[function][0], 4):
            to = called(words[at], at) if at in words else None
            if to is None:
                to = target(words[at], at)  # a tail call
                to = None if to is None or function <= to < function + symbols[function][0] else to
            if to in symbols and to not in found and "::sync::atomic::" in symbols[to][1]:
                found.append(to)
    return found


def ordered(word):
    return next((f"{name}.{'bhwx'[word >> 30]}" for mask, value, name in ORDERED if word & mask == value), None)


def places(words, start, size):
    """[(address, token)] of one function's ordered instructions; a barrier joins the load after it."""
    found = []
    for at in range(start, start + size, 4):
        if words[at] == BARRIER:
            found.append((at, "dmb"))
        elif token := ordered(words[at]):
            if found and found[-1] == (at - 4, "dmb"):
                found[-1] = (at - 4, "dmb;" + token)
            else:
                found.append((at, token))
    return found


def on_a_cycle(words, start, size, site):
    """Whether control can come back to `site` without leaving the function."""
    todo, seen = [site + 4], set()
    while todo:
        at = todo.pop()
        if at == site:
            return True
        if at in seen or not start <= at < start + size:
            continue
        seen.add(at)
        word, to = words[at], target(words[at], at)
        if to is not None:
            todo.append(to)
        if word >> 26 != 5 and word & 0xFFFFFC1F != 0xD65F0000:  # not `b`, not `ret`
            todo.append(at + 4)
    return False


def retries(symbols, words, functions):
    """[(start, size, site)] of the compare-exchanges that are tried again: the instruction, or a call that
    leads to it."""
    leads, found = set(), []
    for function in reversed(functions):
        size = symbols[function][0]
        for at in range(function, function + size, 4):
            if (ordered(words[at]) or "").startswith("casal") or called(words[at], at) in leads:
                leads.add(function)
                if on_a_cycle(words, function, size, at):
                    found.append((function, size, at))
    return found


def check_file(symbols, words, mode):
    """{name: (functions, atoms)}; raises at the first operation that lacks what it needs."""
    named = {name.split("::")[1]: at for at, (_, name) in symbols.items()
             if name.startswith("app::") and name.count("::") == 1}
    result = {}
    for name, expected in EXPECTED[mode].items():
        common.need(name in named, f"{mode}: no function app::{name}")
        functions = reached(symbols, words, named[name])
        atoms = [a for f in functions for a in places(words, f, symbols[f][0])
                 if f != named[name] or mode != "baseline"]
        got = " ".join(token for _, token in atoms)
        common.need(sorted(got.split()) == sorted(expected.split()),
                    f"{mode}: app::{name} has `{got}`, not `{expected}`")
        if name in RETRIES:
            common.need(retries(symbols, words, functions), f"{mode}: app::{name} has no retry path")
        result[name] = (functions, atoms)
    return result


def refused(symbols, words, mode, at, word, what):
    changed = {**words, at: word}
    try:
        check_file(symbols, changed, mode)
    except common.Failed as failure:
        print(f"control: {what} at {at:#x}: {failure}")
        return
    raise common.Failed(f"{what} at {at:#x} passed")


def controls(symbols, words, mode, result):
    functions, atoms = result["read_total"]
    at, token = next((a for a in atoms if a[1].startswith("dmb")), atoms[0])
    refused(symbols, words, mode, at, NOP, f"{token.split(';')[0]} of app::read_total turned into nop")
    at = next(at for at, token in result["read"][1] if token.startswith("ldar"))
    plain = words[at] & 0xC0000000 | 0x39400000 | words[at] & 0x3FF
    refused(symbols, words, mode, at, plain, "ldar of app::read turned into ldr")
    functions = result["mask"][0]
    function, size, site = retries(symbols, words, functions)[0]
    for at in range(function, function + size, 4):
        if target(words[at], at) is not None and not on_a_cycle({**words, at: NOP}, function, size, site):
            refused(symbols, words, mode, at, NOP, "a retry branch of app::mask turned into nop")
            return
    raise common.Failed(f"{mode}: no one branch closes the retry path")


def build(kit, work, mode, linux_target):
    host, library = kit / "bin/rattle-host", kit / "share/rattle/library"
    common.need(host.is_file() and library.is_dir(), f"{kit} is not a hosted compiler's prefix")
    output = work / f"{mode}.{'elf' if linux_target else 's'}"
    crates = [f"{name}=" + ",".join([str(library / name / "src/lib.rt"), *deps])
              for name, deps in cross.LIBRARY.items()]
    common.run(host, "build", "--crate-name", "app", "--library-crates", ",".join(cross.LIBRARY), "--unproved",
               "--target", "aarch64-linux" if linux_target else "aarch64-macos", *MODES[mode],
               "--output", output, *crates, f"app={common.ROOT / 'macos/observe/ordering.rt'},core,std",
               cwd=work, timeout=1800)
    return output


def check(arguments):
    given = arguments.kit or os.environ.get("RATTLE_KIT")
    common.need(given, "no kit: pass --kit PREFIX of a hosted compiler")
    kit = Path(given).resolve()
    with common.scratch() as folder:
        work = Path(folder).resolve()
        for mode in MODES:
            elf = build(kit, work, mode, True)
            program = work / mode
            subprocess.run(["/bin/sh", cross.LINK, build(kit, work, mode, False), program], check=True,
                           stdin=subprocess.DEVNULL, timeout=600)
            said = subprocess.check_output([program], text=True, timeout=60).split()
            common.need(said == ["3", "7", "true", "9", "5", "1"], f"{mode}: the program printed {said}")
            symbols, words = linux(elf)
            # The Mac file holds the same image at another address, without symbols.
            start = min(words)
            image = mac(program)
            delta = min(image) - start
            moved = {at + delta: value for at, value in symbols.items()}
            for system, names, code in (("linux", symbols, words), ("mac", moved, image)):
                result = check_file(names, code, mode)
                print(f"{mode}, {system} file:")
                for name, (functions, atoms) in result.items():
                    print(f"  {name}: " + ", ".join(f"{token} {at:#x}" for at, token in atoms)
                          + (f"; retry path" if name in RETRIES else ""))
                controls(names, code, mode, result)
