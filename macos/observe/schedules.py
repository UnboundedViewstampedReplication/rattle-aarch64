# SPDX-License-Identifier: Apache-2.0
"""The words of the runtime that the barrier schedules are proved over are the ones it is linked from."""

import os
import re
from pathlib import Path

import barriers
import common
import empty

DATA = Path(__file__).resolve().parents[2] / "rattle/compiler/backend/aarch64/proofs/apart/specs/RuntimeWords.antt"
HEAD = """-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- The words of the Mac runtime from the barrier before each call to the barrier after it, or to
-- the call where there is none after. Written by `macos/observe/schedules.py`; do not edit.

from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
"""


def render(program):
    calls = barriers.placed(program)
    places, _ = barriers.words(program)
    text, seen = HEAD, {}
    for call, (name, before, after) in sorted(calls.items()):
        seen[name] = seen.get(name, 0) + 1
        end = after if after is not None else call
        listed = " ∷ ".join(f"0x{places[at]:08x}" for at in range(before, end + 4, 4))
        label = f"{name.strip('_')}_{seen[name]}"
        text += f"\nabbrev pub {label} : List ℕ\n{label} = {listed} ∷ []\n"
    return text


def masked(text):
    """Where a call goes depends on the layout of the file, not on the runtime."""
    return re.sub(r"0x9[4-7][0-9a-f]{6}", "bl", text)


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        program = empty.program(prefix, empty.RUNTIME, folder / "current", "paths.rt")
        text = render(program)
    if os.environ.get("RATTLE_WRITE"):
        DATA.write_text(text)
    common.need(masked(DATA.read_text()) == masked(text), f"{DATA.name} is not the runtime's words")
    print(f"{text.count('abbrev pub')} calls: the words proved over are the linked ones")
