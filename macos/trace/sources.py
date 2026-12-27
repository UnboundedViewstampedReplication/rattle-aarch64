# SPDX-License-Identifier: Apache-2.0
"""Conservative source spans for simple named Rattle functions and three-way edit review."""
from difflib import SequenceMatcher
import hashlib
import re


def sha(data):
    return hashlib.sha256(data).hexdigest()


def masked(text):
    """Preserve offsets and newlines while skipping nested comments and strings."""
    work = list(text)
    i = 0
    while i < len(text):
        start = i
        if text.startswith("//", i):
            i = text.find("\n", i)
            if i < 0:
                i = len(text)
        elif text.startswith("/*", i):
            level, i = 1, i + 2
            while level and i < len(text):
                if text.startswith("/*", i):
                    level, i = level + 1, i + 2
                elif text.startswith("*/", i):
                    level, i = level - 1, i + 2
                else:
                    i += 1
            if level:
                raise ValueError("unclosed comment")
        elif text[i] == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            if i >= len(text):
                raise ValueError("unclosed string")
            i += 1
        elif text[i] == "'" and (char := re.match(r"'(?:\\.|[^'\n])'", text[i:i+5])):
            i += len(char[0])
        else:
            i += 1
            continue
        for offset in range(start, min(i, len(text))):
            if work[offset] != "\n":
                work[offset] = " "
    return "".join(work)


DECL = re.compile(r"^[ \t]*(?:(?:pub(?:\([^)]*\))?|unsafe|async|const)\s+)*fn\s+([A-Za-z_]\w*)\b", re.M)
CLAUSE = re.compile(r"\b(?:requires|ensures|invariant)(?:\s+\w+)?\s*$")


def functions(source):
    raw = source.read_bytes()
    text = raw.decode("utf-8")
    code = masked(text)
    result = {}
    for match in DECL.finditer(code):
        name = match[1]
        if name in result:
            raise ValueError(f"ambiguous declaration of {name}")
        start = match.start()
        while start > 0:
            previous = code.rfind("\n", 0, start - 1) + 1
            attr = code[previous:start].strip()
            if not (attr.startswith("#[") and attr.endswith("]")):
                break
            start = previous
        brace = depth = parens = 0
        for i in range(match.end(), len(code)):
            c = code[i]
            if c in "([":
                parens += 1
            elif c in ")]":
                parens -= 1
            elif c == "{":
                if depth == 0 and not parens and not CLAUSE.search(code[match.start():i]):
                    brace = i
                depth += 1
            elif c == "}":
                depth -= 1
                if brace and depth == 0:
                    break
            elif c == ";" and not depth and not parens:
                raise ValueError(f"no body for {name}")
        else:
            raise ValueError(f"could not bound function {name}")
        result[name] = {
            "function": name,
            "first_line": text.count("\n", 0, start) + 1,
            "declaration_line": text.count("\n", 0, match.start()) + 1,
            "last_line": text.count("\n", 0, i) + 1,
            "contract_sha256": sha(text[start:brace].encode()),
            "span_sha256": sha(text[start:i+1].encode()),
        }
    return result


def changes(original, edited):
    for op, start, end, a, b in SequenceMatcher(None, original, edited, autojunk=False).get_opcodes():
        if op != "equal":
            yield (start, end, edited[a:b])


def overlaps(a, b):
    # Half-open zero-based ranges. Same-boundary insertions are reviewable too.
    if a[0] == a[1]:
        return b[0] <= a[0] <= b[1]
    if b[0] == b[1]:
        return a[0] <= b[0] <= a[1]
    return a[0] < b[1] and b[0] < a[1]


def edits(base, left, right):
    versions = [base, left, right]
    content = [p.read_bytes() for p in versions]
    old, one, two = [raw.splitlines(keepends=True) for raw in content]
    a, b = list(changes(old, one)), list(changes(old, two))
    conflicts = [{"left": list(x[:2]), "right": list(y[:2]), "same_edit": x == y}
                 for x in a for y in b if overlaps(x, y)]
    if base.suffix == ".antt":
        contracts = [{"whole_file": sha(raw)} for raw in content]
    else:
        contracts = [{name: f["contract_sha256"] for name, f in functions(path).items()}
                     for path in versions]
    def changed(after):
        return sorted(k for k in set(contracts[0]) | set(after) if contracts[0].get(k) != after.get(k))
    first, second = changed(contracts[1]), changed(contracts[2])
    if any(p.read_bytes() != raw for p, raw in zip(versions, content)):
        raise ValueError("inputs changed during review")
    return {"base_sha256": sha(content[0]), "overlaps": conflicts,
            "contract_changes": {"left": first, "right": second,
                                 "both": sorted(set(first) & set(second))}}
