#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A program's own account of its launch, compared with the loader model and with dyld's account.

usage: launch.py PREFIX [--wrong]

PREFIX is an installed kit; its elaborator checks the comparison with the model. --wrong expects
the entry four bytes further on, which has to be refused.
"""
from pathlib import Path
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
WC = HERE.parent.parent
REFINEMENT = WC.parent.parent / "rattle/compiler/backend/refinement"


def require(condition, what):
    if not condition:
        sys.exit(f"DIFFERS: {what}")
    print(f"agrees: {what}")


def tables(data):
    """The header with the load commands, the two binding tables and the segments."""
    count, size = struct.unpack_from("<II", data, 16)
    at, info, segments = 32, None, []
    for _ in range(count):
        kind, length = struct.unpack_from("<II", data, at)
        if kind == 0x80000022:
            info = struct.unpack_from("<10I", data, at + 8)
        if kind == 0x19:
            name = data[at + 8:at + 24].rstrip(b"\0").decode()
            address, _, offset, file_size, _, rights = struct.unpack_from("<QQQQII", data, at + 24)
            segments.append((name, address, offset, file_size, rights))
        at += length
    return (data[:32 + size], data[info[2]:info[2] + info[3]],
            data[info[6]:info[6] + info[7]], segments)


def numbers(items):
    return "[ " + ",\n    ".join(
        ", ".join(str(n) for n in items[i:i + 16]) for i in range(0, len(items), 16)) + " ]" \
        if items else "[]"


def module(file_size, header, bind, lazy, seen, entry):
    rights = [right for _, right in sorted(seen["protection"].items())]
    slots = ",\n    ".join(
        f"(({segment}, {place}), {numbers(list(name.encode()))})"
        for segment, place, name, _ in seen["slot"])
    unfolding = (
        "unfolding M.plan M.planned M.values M.number M.items M.item M.segment_of M.main_of\n"
        "    M.segments M.entries M.start M.with_header M.all_mappable M.mappable M.can_read\n"
        "    M.can_write M.can_execute M.entry_of L.uleb L.named L.bound L.repeated L.named_of\n"
        "    L.binds L.read_binds entry_at rights_of after_fixups found_in among all_among\n"
        "    bound_as_seen count_of same\n")
    return f"""-- Written by launch.py from a program and what it found of its own launch.
use Darwin.MachO as M
use Darwin.NativeLayout as L
from Darwin.MachO use Segment
from Prim.Native.Nat use suc, zero, ℕ, ◌%◌, ◌+◌, ◌/◌
from native.Bool use eqb
from native.List use length
from std.Bool use Bool, cond, false, true, ◌&&◌, ◌||◌
from std.List use List, [], ◌++◌, ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

abbrev pub header : List ℕ
header = {numbers(list(header))}

abbrev pub bind : List ℕ
bind = {numbers(list(bind))}

abbrev pub lazy_bind : List ℕ
lazy_bind = {numbers(list(lazy))}

-- The imported pointers: segment and place, and the symbol in which each one's address lies.
abbrev pub seen_slots : List (L.Slot × List ℕ)
seen_slots = [
    {slots} ]

unfoldable pub entry_at : (slide : ℕ) → Option M.Loaded → ℕ
entry_at slide none = 0
entry_at slide (some loaded) = M.entry_of slide loaded

-- A segment with the flag 0x10 is made read-only once dyld has written its pointers.
unfoldable pub after_fixups : Segment → ℕ
after_fixups s = cond (eqb (s.flags / 16 % 2) 1) 1 s.rights

unfoldable pub rights_of : List Segment → List ℕ
rights_of [] = []
rights_of (s ∷ rest) =
    cond (eqb s.file_size 0) (rights_of rest) (after_fixups s ∷ rights_of rest)

unfoldable pub found_in : Option M.Loaded → List ℕ
found_in none = []
found_in (some loaded) = rights_of loaded.segments

unfoldable pub among : L.Bound → List (L.Slot × List ℕ) → Bool
among _ [] = false
among b (((segment, place), name) ∷ rest) =
    eqb b.slot.0 segment && eqb b.slot.1 place && same b.name name || among b rest

unfoldable pub all_among : List L.Bound → List (L.Slot × List ℕ) → Bool
all_among [] _ = true
all_among (b ∷ rest) seen = among b seen && all_among rest seen

unfoldable pub count_of : List L.Bound → ℕ
count_of [] = 0
count_of (_ ∷ rest) = suc (count_of rest)

-- Every pointer that the tables bind is one that was seen, with its name, and there are no others.
unfoldable pub bound_as_seen : Option (List L.Bound) → Option (List L.Bound) → Bool
bound_as_seen (some eager) (some lazy) =
    all_among (eager ++ lazy) seen_slots && eqb (count_of (eager ++ lazy)) (length seen_slots)
bound_as_seen _ _ = false

pub entry : entry_at {seen["slide"]} (M.plan {file_size} header) ≡ {entry}
{unfolding}entry = refl

pub slide_is_whole_pages : {seen["slide"]} % M.page ≡ 0
slide_is_whole_pages = refl

pub protections : found_in (M.plan {file_size} header) ≡ {numbers(rights)}
{unfolding}protections = refl

pub imports : bound_as_seen (L.read_binds 1 bind) (L.read_binds 1 lazy_bind) ≡ true
{unfolding}imports = refl
"""


SAME = """
unfoldable pub same : List ℕ → List ℕ → Bool
same [] [] = true
same (a ∷ rest) (b ∷ others) = eqb a b && same rest others
same _ _ = false
"""


def main():
    kit, wrong = Path(sys.argv[1]).resolve(strict=True), sys.argv[2:] == ["--wrong"]
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        program = work / "probe"
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-O1", "-Wall", str(HERE / "probe.s"),
                        str(HERE / "probe.c"), "-Wl,-e,_probe_entry", "-Wl,-no_fixup_chains",
                        "-o", str(program)], check=True)
        quiet = {**os.environ, "DYLD_BIND_AT_LAUNCH": "1"}
        run = subprocess.run([str(program), folder], env={
            **quiet, "DYLD_PRINT_SEGMENTS": "1", "DYLD_PRINT_BINDINGS": "1"},
            capture_output=True, text=True, check=True)
        seen = {"register": {}, "protection": {}, "slot": []}
        for line in run.stdout.splitlines():
            word = line.split()
            if word[0] == "register":
                seen["register"][word[1]] = int(word[2])
            elif word[0] == "slide":
                seen["slide"] = int(word[1])
            elif word[0] == "segment":
                seen["protection"][int(word[1])] = int(word[4])
            elif word[0] == "slot":
                seen["slot"].append((int(word[1]), int(word[2]), word[3], word[4]))
            elif word[0] == "stack":
                seen["stack"] = {word[i]: int(word[i + 1]) for i in range(1, len(word), 2)}
        data = program.read_bytes()
        header, bind, lazy, segments = tables(data)

        # The bytes of what cannot be written are the file's: MachO.contents says so.
        for index, (name, _, offset, size, rights) in enumerate(segments):
            if size and not rights & 2:
                require((work / f"segment{index}").read_bytes() == data[offset:offset + size],
                        f"the bytes of {name} are the file's")
        # The model says nothing of registers and stack. These are what a C program's main gets.
        stack, register = seen["stack"], seen["register"]
        for what in ("argv_end_null", "envp_after_argv", "apple_after_envp", "sp_aligned",
                     "sp_below_argv"):
            require(stack[what] == 1, f"stack: {what}")
        require(stack["protection"] == 3, "stack: can be read and written, not executed")
        require(register["x0"] == 2, "x0 is the number of arguments")

        # dyld's own words about the same launch.
        text = next(s for s in segments if s[0] == "__TEXT")
        said = re.search(r"__TEXT \(r\.x\) 0x([0-9A-F]+)->", run.stderr)
        require(said and int(said[1], 16) - text[1] == seen["slide"], "dyld states the same slide")
        # dladdr drops a leading underscore. dyld prints a symbol's name as the tables have it.
        bound = re.findall(r"<probe/bind#\d+> -> 0x[0-9a-fA-F]+ <[^/]+/([^>]+)>", run.stderr)
        raw = {name.removeprefix("_"): name for name in bound}
        raw.update({name: name for name in bound if not name.startswith("_")})
        seen["slot"] = [(segment, place, raw.get(name, "?" + name), image)
                        for segment, place, name, image in seen["slot"]]
        require(sorted(bound) == sorted(name for _, _, name, _ in seen["slot"]),
                "dyld states the same imported symbols")

        specs = work / "darwin" / "specs"
        specs.mkdir(parents=True)
        for name in ("MachO", "NativeLayout"):
            shutil.copy(WC / "src" / f"{name}.antt", specs)
        expected = seen["register"]["pc"] + (4 if wrong else 0)
        written = module(len(data), header, bind, lazy, seen, expected)
        head, rest = written.split("-- The imported pointers", 1)
        (specs / "LaunchSeen.antt").write_text(
            head + SAME.lstrip("\n") + "\n-- The imported pointers" + rest, encoding="utf-8")
        command = [sys.executable, "-B", str(HERE.parent / "check_antt.py"), "--kit", str(kit),
                   f"darwin={work / 'darwin'}"]
        for name, library in (("RattleBehavior", "behavior"), ("RattleInstances", "instances"),
                              ("RattleFunction", "function")):
            command += ["--on", f"{name}={REFINEMENT / library / 'src'}",
                        "--rename", f"{name}={name}"]
        checked = subprocess.run(command + ["--rename", "Darwin=darwin"],
                                 capture_output=True, text=True)
        output = checked.stdout + checked.stderr
        if wrong:
            require(checked.returncode and "entry = refl" in output,
                    "the wrong entry is flagged: theorem `entry`")
            print(next(line for line in output.splitlines() if line.startswith("error")))
        else:
            if checked.returncode:
                print(output[-3000:])
            require(not checked.returncode,
                    "with the model: entry, slide, protections and imported pointers")


if __name__ == "__main__":
    main()
