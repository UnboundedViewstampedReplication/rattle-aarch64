#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Tests on a real program the fields of `Unproved` (../src/Program.antt) that reading decides.

Usage: unproved.py MAIN OBJECT..., where MAIN is the path of the program's `main` (`hello::main`) and
the objects are those that `link` is given: the program's and the libraries'.

The definitions that it checks are those that `main` reaches through relocations and pointers, as
`link` loads them, and, if one of the objects is the `.defs` file that runtime.sh writes, the
runtime's and all that those reach. Without it a field that holds here can still fail on the runtime's.
Not in that file: `codegen`'s byte routines.
It exits with 1 if a field doesn't hold.
"""

import collections
import sys

import objects
from objects import DESCRIPTORS, FUNCTION, RUNTIME, STATIC, THREAD_LOCAL, THUNK

FIELDS = {"Branch26", "Page21", "Low12", "WordLow", "WordHigh"}
INPUT_BYTES, INPUT_BOUNDS, INPUT_POINTERS = 2000, 2001, 2002


def is_from_linux(symbol):
    return symbol[0] == STATIC and symbol[1] in (INPUT_BYTES, INPUT_POINTERS)


def is_from_start(symbol):
    return symbol[:2] == (RUNTIME, "Settings") or symbol[:2] == (STATIC, INPUT_BOUNDS)


def reached(definitions, main):
    by_symbol = {it["symbol"]: it for it in definitions}
    start = next(it for it in definitions if it["name"] == main and it["symbol"][0] == FUNCTION)
    wanted, seen, missing = [start["symbol"]], {}, set()
    wanted += [it["symbol"] for it in definitions if it.get("runtime")]
    while wanted:
        symbol = wanted.pop()
        if symbol in seen:
            continue
        it = by_symbol.get(symbol)
        if it is None:
            missing.add(symbol)
            continue
        seen[symbol] = it
        wanted += [r[2] for r in it["relocations"]] + [p[1] for p in it["pointers"]]
    return list(seen.values()), missing


def check(definitions, by_symbol):
    """Each field, and the places where it fails."""
    wrong = collections.defaultdict(list)
    names = ["fields", "has_room", "branches_are_at_words", "branches_go_to_code",
             "start_names_are_data",
             "can_link's share: no code is a thread local's or on Linux's stack",
             "can_link's share: no reference is to Linux's stack",
             "can_link's share: each descriptor has its thunk",
             "can_link's share: each pointer is inside its definition",
             "can_link's share: the symbol suits the contents"]
    for name in names:
        wrong[name] = []
    for it in definitions:
        symbol, kind, name = it["symbol"], it["kind"], it["name"]
        for offset, _, _ in it["pointers"]:
            if offset + 8 > it["size"]:
                wrong["can_link's share: each pointer is inside its definition"].append(name)
        if is_from_start(symbol) and kind == "Code":
            wrong["start_names_are_data"].append(name)
        if symbol[0] == DESCRIPTORS and (THUNK, symbol[1], None) not in by_symbol:
            wrong["can_link's share: each descriptor has its thunk"].append(name)
        suits = {FUNCTION: kind == "Code", THREAD_LOCAL: kind == "ThreadLocal",
                 STATIC: not is_from_linux(symbol) and kind != "ThreadLocal"}
        if not suits.get(symbol[0], kind != "ThreadLocal"):
            wrong["can_link's share: the symbol suits the contents"].append(name)
        if kind != "Code":
            continue
        if is_from_linux(symbol) or symbol[0] == THREAD_LOCAL:
            wrong["can_link's share: no code is a thread local's or on Linux's stack"].append(name)
        for offset, field, target in it["relocations"]:
            where = f"{name}+{offset} {field}"
            if field not in FIELDS:
                wrong["fields"].append(where)
            if offset + 4 > len(it["bytes"]):
                wrong["has_room"].append(where)
            if field == "Branch26" and offset % 4:
                wrong["branches_are_at_words"].append(where)
            if field == "Branch26" and target in by_symbol and by_symbol[target]["kind"] != "Code":
                wrong["branches_go_to_code"].append(where)
            if is_from_linux(target):
                wrong["can_link's share: no reference is to Linux's stack"].append(where)
    return wrong


def main():
    definitions = [it for path in sys.argv[2:] for it in objects.definitions(path)]
    loaded, missing = reached(definitions, sys.argv[1])
    by_symbol = {it["symbol"]: it for it in loaded}
    kinds = collections.Counter(it["kind"] for it in loaded)
    runtime = sum(it.get("runtime", False) for it in loaded)
    print(f"{len(loaded)} of {len(definitions)} definitions reached, {runtime} of them the runtime's: "
          f"{dict(kinds)}")
    print(f"{len(missing)} symbols reached that no object defines: "
          f"{dict(collections.Counter(s[0] for s in missing))}")
    fields = collections.Counter(r[1] for it in loaded for r in it["relocations"])
    print(f"relocations: {dict(fields)}")
    wrong = check(loaded, by_symbol)
    for name, places in wrong.items():
        print(("FAILS " if places else "ok    ") + name
              + (f": {len(places)} places, such as {places[:3]}" if places else ""))
    return 1 if any(wrong.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
