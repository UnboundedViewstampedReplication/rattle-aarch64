#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write the theorem file of the supported Mac profile, or check that it is current.

  python3 -B macos/host/profile.py            check Profile.antt
  python3 -B macos/host/profile.py --write    write it again

The profile is the wrappers that table.tsv marks supported or partial. Their argument kinds are read from the
library's declarations and their descriptor effects from the table. What a call may be passed and what it does
to the model's descriptors is stated below, and the file holds one theorem for each statement.
"""
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
import table

LIBRARY = table.ROOT / "rattle/library/std/src/os/linux.rt"
MACRUN = table.ROOT / "rattle/compiler/backend/aarch64/proofs/refinement/macrun"
PROFILE = MACRUN / "profile/src/Lib.antt"
# The profile's calls that a Mac proof chain moves, against Trusted.antt. It needs the whole proof stack.
MOVED = MACRUN / "specs/Lemmas/Moved.antt"
# Allowed calls: name -> (command index, command words, test of the arguments). Any other name takes anything.
ALLOWED = {
    "open": (0, [], "may_open (argument 0) (argument 1)"),
    "openat": (0, [], "may_open (argument 1) (argument 2)"),
    "renameat2": (0, [], "leb (argument 2) 2"),
    "fcntl_dupfd": (1, [0], "true"),
    "fcntl_getfd": (1, [1], "true"),
    "ioctl_tiocoutq": (1, [21521], "on_a_descriptor argument"),
    "clock_gettime": (0, [], "has_only (argument 0) 7"),
    "socket": (0, [], "is_plain_socket argument"),
    "accept": (0, [], "has_room 1 argument"),
    "getsockname": (0, [], "has_room 1 argument"),
    "setsockopt_sndbuf": (1, [1, 7], "true"),
    "setsockopt_rcvbuf": (1, [1, 8], "true"),
    "setsockopt_linger": (1, [1, 13], "starts_with [ 1, 13 ] [ argument 1, argument 2 ] && eqb (argument 3) 1"
                                  " && eqb (argument 4) 8"),
    "sendto": (0, [], "has_only (argument 2) 0x7bff_ffef && not (has_flag (argument 2) 0x2000_0000)"
                      " && (eqb (argument 3) 1 || eqb (argument 4) 0)"),
    "getsockopt_type": (1, [1, 3], "has_room 3 argument"),
    "getsockopt_tcp_info": (1, [6, 11], "has_room 3 argument"),
    "recvfrom": (0, [], "has_only (argument 2) 0x7dff_ffde && has_room 3 argument"),
    "accept4_no_address": (0, [], "eqb (argument 1) 0 && eqb (argument 2) 0"),
    "recvfrom_no_address": (0, [], "has_only (argument 2) 0x7dff_ffde && eqb (argument 3) 0"),
    "select": (0, [], "is_plain_select (argument 0) 0"),
    "pselect6": (0, [], "is_plain_select (argument 0) (argument 5)"),
}
# The model's descriptors: (gives one, fills two, replaces one, closes). Any other name leaves them alone.
EFFECTS = {**{n: (True, False, False, False) for n in ("dup", "open", "openat", "socket", "accept", "accept4_no_address",
                                                      "fcntl_dupfd")},
           "pipe": (False, True, False, False), "dup2": (False, False, True, False),
           "dup3": (False, False, True, False), "close": (False, False, False, True)}


def profile():
    """{name: table effect words} of the supported and partial wrappers."""
    found = {}
    for line in table.TABLE.read_text().splitlines()[2:]:
        row = line.split("\t")
        for name in re.findall(r"(\w+)\((?:supported|partial)\)", row[1]):
            found[name] = row[4].split()
    return found


def kinds(name):
    """The kinds of the registers that the wrapper passes, as the library declares them."""
    text = LIBRARY.read_text().split("\nmod raw {", 1)[1]
    parameters = re.search(rf'#\[system_call = "{name}"\]\s*pub unsafe fn \w+\((.*?)\)', text)[1]
    return ["pointer" if kind.startswith("*") else {"u32": "word32", "usize": "word"}[kind]
            for kind in (p.split(": ", 1)[1] for p in parameters.split(", ") if p)]


def boolean(it):
    return "true" if it else "false"


def written():
    lines = ["""-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- Written by macos/host/profile.py. The supported Mac profile against the library's signatures, permissions and
-- model of descriptors. No text here is trusted: each statement is proved.

from Prim.Native.Nat use suc, ℕ
from Prim.Native.String use String
from RattleDenotation.Platform use SystemRequest
from RattleLinuxDescriptors.Table use fills_two, is_among, replaces_one, returns_one
from RattleLinuxSignatures.Signatures use
    has_flag, has_only, has_room, is_plain_select, is_plain_socket, may_open, named, on_a_descriptor, starts_with, test_of
from RattleSpecs.SystemCalls use
    CallSignature, Parameter, fills_bytes, fills_items, next_u32, next_usize, returns_number, returns_word,
    sends_bytes, sends_items, sends_string, starts_as, takes_u32, takes_usize, updates_entries
from native.Bool use eqb, leb
from std.Bool use false, not, true, ◌&&◌, ◌||◌
from std.List use List, [], ◌++◌, ◌∷◌
from std.Path use refl, ◌≡◌

pub data Kind : Type 0 where
  word32 word pointer : Kind

-- The registers that an operand takes: a buffer is a pointer, with its size if the signature says it has one.
abbrev pub operands : List Parameter → List Kind
operands [] = []
operands (starts_as _ ∷ rest) = operands rest
operands (takes_u32 ∷ rest) = word32 ∷ operands rest
operands (takes_usize ∷ rest) = word ∷ operands rest
operands (sends_bytes ∷ rest) = pointer ∷ word ∷ operands rest
operands (fills_bytes ∷ rest) = pointer ∷ word ∷ operands rest
operands (sends_items (next_u32 _) ∷ rest) = pointer ∷ word32 ∷ operands rest
operands (sends_items (next_usize _) ∷ rest) = pointer ∷ word ∷ operands rest
operands (fills_items (next_u32 _) _ ∷ rest) = pointer ∷ word32 ∷ operands rest
operands (fills_items (next_usize _) _ ∷ rest) = pointer ∷ word ∷ operands rest
operands (updates_entries ∷ rest) = pointer ∷ word32 ∷ operands rest  -- with the number of entries
operands (_ ∷ rest) = pointer ∷ operands rest

-- A string's size comes after all the other operands.
abbrev pub sizes : List Parameter → List Kind
sizes [] = []
sizes (sends_string ∷ rest) = word ∷ sizes rest
sizes (_ ∷ rest) = sizes rest

abbrev pub kinds : CallSignature → List Kind
kinds (returns_number parameters _ _) = operands parameters ++ sizes parameters
kinds (returns_word parameters _) = operands parameters ++ sizes parameters
kinds _ = []

-- A request of this name with the arguments 0 and 1, so that a copy onto itself does not hide a copy.
abbrev pub asks : String → SystemRequest
asks name = record { name = name; arguments = [ 0, 1 ]; sent = [] }
"""]
    for name, effect in profile().items():
        shape = kinds(name)
        lines.append(f'pub {name}_arguments : kinds (named "{name}") ≡ [{" " + ", ".join(shape) + " " if shape else ""}]\n'
                     f"{name}_arguments = refl\n")
        index, words, test = ALLOWED.get(name, (0, [], "true"))
        command = "[ " + ", ".join(map(str, words)) + " ]" if words else "[]"
        lines.append(f'pub {name}_permission : (argument : ℕ → ℕ)\n'
                     f'    → test_of "{name}" argument\n'
                     f"      ≡ starts_with {command} [ argument {index}, argument (suc {index}) ] && ({test})\n"
                     f"{name}_permission argument = refl\n")
        one, two, replaces, closes = EFFECTS.get(name, (False,) * 4)
        lines.append(f'pub {name}_model :\n    returns_one (asks "{name}") ≡ {boolean(one)}\n'
                     f'    × fills_two (asks "{name}") ≡ {boolean(two)}\n'
                     f'    × replaces_one (asks "{name}") ≡ {boolean(replaces)}\n'
                     f'    × is_among (asks "{name}") [ "close" ] ≡ {boolean(closes)}\n'
                     f"{name}_model = (refl, refl, refl, refl)\n")
        # Where the model gives or removes a number, the table's code must be able to.
        lines.append(f'pub {name}_table :\n'
                     f'    (not (returns_one (asks "{name}") || fills_two (asks "{name}"))'
                     f' || {boolean("opens" in effect)} || {boolean("copies" in effect)}) ≡ true\n'
                     f'    × (not (replaces_one (asks "{name}")) || {boolean("copies" in effect)}) ≡ true\n'
                     f'    × (not (is_among (asks "{name}") [ "close" ]) || {boolean("closes" in effect)}) ≡ true\n'
                     f"{name}_table = (refl, refl, refl)\n")
    return "\n".join(lines)


def chain():
    moved = table.moved()
    lines = ["""-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- Written by macos/host/profile.py. The calls of the supported Mac profile with no buffer that a Mac proof chain
-- moves have the number of arguments and the command that Trusted.antt lists.

from Rattle.macrun.specs.Trusted use command_of, is_listed, plain_calls
from std.Bool use true
from std.Option use none, some
from std.Path use refl, ◌≡◌
"""]
    for name in profile():
        if moved.get(name, "").startswith("plain"):
            words = ALLOWED.get(name, (0, [], ""))[1]
            lines.append(f'pub {name}_moved :\n    is_listed plain_calls "{name}" {len(kinds(name))} ≡ true\n'
                         f'    × command_of "{name}" ≡ {f"some {words[0]}" if words else "none"}\n'
                         f"{name}_moved = (refl, refl)\n")
    return "\n".join(lines)


def main():
    if sys.argv[1:] == ["--write"]:
        PROFILE.write_text(written())
        MOVED.write_text(chain())
        print(f"wrote {len(profile())} calls")
        return 0
    if PROFILE.read_text() != written() or MOVED.read_text() != chain():
        print(f"{PROFILE.name} or {MOVED.name} is not what the table and the library give: profile.py --write")
        return 1
    print(f"{PROFILE.name} is current: {len(profile())} calls")
    return 0


if __name__ == "__main__":
    sys.exit(main())
