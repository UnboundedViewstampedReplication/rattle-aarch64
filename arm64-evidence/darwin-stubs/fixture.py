#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the stubs and the gate's entry of a Mac program with the words of specs/Stubs.antt.

usage: fixture.py CHECKER PROGRAM

CHECKER is checker.py, which checks a copy of this folder with the compiler of the kit.
PROGRAM is one that the kit's rattle-native wrote. Its words are written into a module of AnTT with one
declaration each, which the kernel checks against the functions of specs/Stubs.antt. Then one word of a copy
is changed, and the check has to name that word. """
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
NAMES = ("read_thread", "clear_low", "adrp_key", "load_key", "load_frame", "save_x0",
         "adrp_back", "add_back", "save_back", "to_gate")


def segments(data):
    """The segments of a thin Mach-O file, and its sections by name."""
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise ValueError("not a 64-bit Mach-O file")
    found, sections, at = {}, {}, 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19:
            name = data[at + 8:at + 24].rstrip(b"\0").decode()
            address, _, offset, length = struct.unpack_from("<QQQQ", data, at + 24)
            found[name] = (address, offset, length)
            for i in range(struct.unpack_from("<I", data, at + 64)[0]):
                section = at + 72 + 80 * i
                start, bytes_ = struct.unpack_from("<QQ", data, section + 32)
                sections[data[section:section + 16].rstrip(b"\0").decode()] = (
                    start, struct.unpack_from("<I", data, section + 48)[0], bytes_)
        at += size
    return found, sections


def words_of(data):
    """The words of the program, by address, in each segment that holds the guest's code or the runtime's."""
    found, sections = segments(data)
    words = {}
    for name in ("__TEXT", "__RSTUBS", "__RTEXT"):
        if name in found:
            address, offset, length = found[name]
            words[name] = {address + i: struct.unpack_from("<I", data, offset + i)[0]
                           for i in range(0, length, 4)}
    return words, found, sections


def far(word):
    """The distance in bytes of a `b` at this word."""
    words = word & 0x3FFFFFF
    return 4 * (words - 2 ** 26 if words >= 2 ** 25 else words)


def module(data, gate_names):
    """The module that states the program's words, and how many stubs it has."""
    if len(gate_names) != 40:
        raise ValueError("specs/Stubs.antt doesn't name the 40 words of the gate's entry")
    words, _, sections = words_of(data)
    meta, offset, _ = sections["__rmeta"]
    _, gate_by, key_by = struct.unpack_from("<Qii", data, offset)
    gate, key = meta + gate_by, meta + key_by
    guest = {**words.get("__RSTUBS", {}), **words["__RTEXT"]}
    stubs = [at for at, word in sorted(guest.items())
             if word == 0xD53BD070 and guest.get(at + 4) == 0x927DF210]
    calls = {}
    for at, word in words["__RTEXT"].items():
        if word >> 26 == 5 and at + far(word) in stubs:
            calls.setdefault(at + far(word), []).append(at)
    if not stubs or sorted(calls) != stubs or any(len(sites) != 1 for sites in calls.values()):
        raise ValueError("the program's stubs aren't each led to by one branch")
    lines = ["from Rattle.darwin_stubs.specs.Stubs use", "    " + ", ".join(
        ["add_word", "adrp_word", "branch", "clear_low", "load_frame", "load_word", "pages",
         "read_thread", "save_back", "save_x0", *gate_names]),
        "from std.Option use some", "from std.Path use refl, ◌≡◌"]

    def state(name, computed, word):
        lines.append(f"\npub {name} : {computed} ≡ {word}\n{name} = refl")

    for n, stub in enumerate(stubs):
        site = calls[stub][0]
        back = site + 4
        computed = ("read_thread", "clear_low", f"adrp_word (pages {stub + 8} {key})",
                    f"load_word {key}", "load_frame", "save_x0",
                    f"adrp_word (pages {stub + 24} {back})", f"add_word {back}", "save_back",
                    f"branch {stub + 36} {gate}")
        state(f"stub{n}_call", f"branch {site} {stub}", f"some 0x{guest[site]:08X}")
        for i, (name, term) in enumerate(zip(NAMES, computed)):
            word = f"0x{guest[stub + 4 * i]:08X}"
            state(f"stub{n}_{name}", term, f"some {word}" if name == "to_gate" else word)
    for i, name in enumerate(gate_names):
        state(f"at_{name}", name, f"0x{words['__TEXT'][gate + 4 * i]:08X}")
    return "\n".join(lines) + "\n", len(stubs), stubs[0]


def checked(checker, text, work):
    """The checker's answer on the crate with the module added to its proofs."""
    shutil.copytree(HERE, work, ignore=shutil.ignore_patterns("*.py", "*.sh", "__pycache__"))
    (work / "proofs/Fixture.antt").write_text(text, encoding="utf-8")
    with (work / "proofs/Lib.antt").open("a") as modules:
        modules.write("pub mod Fixture\n")
    result = subprocess.run([sys.executable, "-I", "-B", checker, work], capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    checker, data = Path(argv[0]).resolve(), Path(argv[1]).read_bytes()
    gate_names = re.findall(r"^(?:abbrev )?pub (gate_\w+) : ℕ$", (HERE / "specs/Stubs.antt").read_text(encoding="utf-8"), re.M)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        text, count, first = module(data, gate_names)
        status, said = checked(checker, text, work / "whole")
        if status or re.search(r"ON TRUST|warning", said):
            sys.exit("error: the program's words aren't the proved ones:\n" + said)
        print(f"same: {count} stubs, the branches to them and {len(gate_names)} words of the gate's entry")
        # One bit of the first stub's `adrp` for the key.
        found, _ = segments(data)
        for address, offset, length in (found[n] for n in ("__RSTUBS", "__RTEXT") if n in found):
            if address <= first < address + length:
                at = offset + first - address + 8
        altered = bytearray(data)
        altered[at] ^= 0x20
        status, said = checked(checker, module(bytes(altered), gate_names)[0], work / "altered")
        if not status or "stub0_adrp_key" not in said:
            sys.exit("error: a changed word wasn't reported by name:\n" + said)
        print(said[said.index("error:"):][:900])
        print("refused: one changed word, reported as stub0_adrp_key")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, KeyError, struct.error) as error:
        sys.exit(f"fixture: {error}")
