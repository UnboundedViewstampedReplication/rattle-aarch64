# SPDX-License-Identifier: Apache-2.0
"""Which of another editor's changed declarations an editor's own changes use.

A textual reading of crate-root functions, types and constants: it sees no
types, modules or methods, so it can notify too much and too little.
"""
import re

import sources

ITEM = re.compile(r"^[ \t]*(?:pub(?:\s*\([^)]*\))?\s+)?(struct|enum|type|const|static)\s+([A-Za-z_]\w*)", re.M)


def parts(path, text):
    """name -> (kind, header without clauses, whole header, whole declaration)."""
    code = sources.masked(text)
    found = {}
    for name, (start, _, brace, end) in sources.declarations(text).items():
        header = text[start:brace]
        clause = re.search(r"\b(?:requires|ensures|always|canceled|panics_only_if|spec|total_if)\b",
                           code[start:brace])
        bare = header[:clause.start()] if clause else header
        found[name] = ("fn", squeeze(bare), squeeze(header), squeeze(text[start:end]))
    for match in ITEM.finditer(code):
        kind, name = match.groups()
        if code.count("{", 0, match.start()) != code.count("}", 0, match.start()):
            continue  # Inside a function or an impl.
        depth, at = 0, match.end()
        while at < len(code):
            depth += {"{": 1, "(": 1, "[": 1, "}": -1, ")": -1, "]": -1}.get(code[at], 0)
            at += 1
            if depth == 0 and code[at - 1] in ";}":
                break
        whole = squeeze(text[match.start():at])
        found[name] = (kind, whole, whole, whole)
    return found


def squeeze(text):
    """Without comments' and layout's differences."""
    code = sources.masked(text)
    kept = "".join(c if m == c or c in "\"'" else m for c, m in zip(text, code))
    return " ".join(kept.split())


def declarations(texts):
    found = {}
    for path, text in texts.items():
        if path.endswith((".rt", ".rs")):
            for name, value in parts(path, text).items():
                found[name] = (path, *value)
    return found


def changed(before, after):
    """name -> what about it changed: type, signature, contract, body, added or removed."""
    old, new = declarations(before), declarations(after)
    result = {}
    for name in old.keys() | new.keys():
        if name not in old or name not in new:
            result[name] = "added" if name in new else "removed"
            continue
        (_, kind, bare, header, whole), (_, _, bare2, header2, whole2) = old[name], new[name]
        if whole == whole2:
            continue
        if kind != "fn":
            result[name] = "type"
        else:
            result[name] = "signature" if bare != bare2 else "contract" if header != header2 else "body"
    return result


def notices(mine_base, mine, other_name, other_base, other_built):
    """What the other editor's built changes mean for my changes."""
    theirs, own = changed(other_base, other_built), changed(mine_base, mine)
    if not theirs or not own:
        return []
    mine_now, built = declarations(mine), declarations(other_built)
    result = []
    for name, kind in sorted(theirs.items()):
        word = re.compile(rf"\b{re.escape(name)}\b")
        used_by = sorted(n for n in own if n != name and n in mine_now and word.search(mine_now[n][4]))
        if not used_by and name not in own:
            continue
        item = {"from": other_name, "name": name, "change": kind, "used_by": used_by,
                "both_changed": name in own}
        if kind in ("type", "signature", "contract") and name in built:
            item["now"] = built[name][3]
        result.append(item)
    return result
