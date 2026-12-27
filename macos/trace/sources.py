# SPDX-License-Identifier: Apache-2.0
"""Conservative source spans for simple named Rattle functions and three-way edit review."""
from difflib import SequenceMatcher
import hashlib
import re


def sha(data):
    return hashlib.sha256(data).hexdigest()


RAW_STRING = re.compile(r'(?<!\w)(?:br|cr|r)(#*)"')
CHAR = re.compile(r"'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.)|[^'\n])'")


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
        elif text[i] in "bcr" and (raw := RAW_STRING.match(text, i)):
            marker = '"' + raw[1]
            end = text.find(marker, raw.end())
            if end < 0:
                raise ValueError("unclosed raw string")
            i = end + len(marker)
        elif text[i] == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            if i >= len(text):
                raise ValueError("unclosed string")
            i += 1
        elif text[i] == "'" and (char := CHAR.match(text, i)):
            i += len(char[0])
        else:
            i += 1
            continue
        for offset in range(start, min(i, len(text))):
            if work[offset] != "\n":
                work[offset] = " "
    return "".join(work)


DECL = re.compile(r"\s*(?:(?:pub(?:\s*\([^)]*\))?|unsafe|async|const|extern|asm)\s+)*"
                  r"fn\s+([A-Za-z_]\w*)\b")
# compiler/syntax/src/parser/{types,signatures}.rt. Quoted targets after
# `for` have already been masked. A clause can have a star and a label.
CLAUSE = re.compile(r"\b(?:(?:requires|ensures|always|canceled|panics_only_if|spec|total_if|invariant)"
                    r"(?:\s*\*\s*\w*|\s+\w+)?|ghost\s+\w+\s*:|for)\s*$")
AFTER_BODY = re.compile(r"\s*[>{,+]")
FIRST = re.compile(r"\S")


def groups(code):
    """Yield only complete outermost groups and statement separators."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = []
    for token in re.finditer(r"[()\[\]{};]", code):
        c = token[0]
        if c in pairs:
            if not stack:
                start = token.start()
            stack.append(pairs[c])
        elif c == ";":
            if not stack:
                yield token.start(), token.end()
        else:
            if not stack or stack.pop() != c:
                raise ValueError("unbalanced source delimiters")
            if not stack:
                yield start, token.end()
    if stack:
        raise ValueError("unbalanced source delimiters")


def declarations(text):
    """Map unique crate-root names to attribute, declaration and body bounds."""
    code = masked(text)
    result = {}
    start = decl = 0
    pending = None
    for pos, end in groups(code):
        # A declaration cannot start in a module, method, macro argument,
        # attribute or function body. Only an outer attribute belongs to it.
        if code[pos] == "[":
            prefix = code[decl:pos].strip()
            if prefix == "#!":
                start = decl = end
            elif prefix == "#":
                decl = end
            continue
        if code[pos] == "(":
            continue
        if pending is None:
            match = DECL.match(code, decl, pos)
            if not match:
                start = decl = end
                continue
            name = match[1]
            if name in result:
                raise ValueError(f"ambiguous declaration of {name}")
            header = code[match.end():pos]
        else:
            header = code[pending:pos]
        if code[pos] == ";":
            # A declaration without a body (e.g. a system call) cannot
            # supply source for the code behind that name.
            start = decl = end
            pending = None
            continue
        if CLAUSE.search(header):
            pending = end
            continue
        if (pending is not None and header.strip()) or re.search(r"(?:\w\s*!|<)\s*$", header):
            raise ValueError(f"ambiguous body of {name}")
        # A brace inside a const generic or a missed clause is not the body.
        if AFTER_BODY.match(code, end):
            raise ValueError(f"ambiguous body of {name}")
        first = FIRST.search(code, start, pos).start()
        definition = FIRST.search(code, decl, pos).start()
        result[name] = first, definition, pos, end
        start = decl = end
        pending = None
    if pending is not None:
        raise ValueError(f"could not bound function {name}")
    return result


def functions(source):
    text = source.read_bytes().decode("utf-8")
    result = {}
    for name, (start, decl, brace, end) in declarations(text).items():
        result[name] = {
            "function": name,
            "first_line": text.count("\n", 0, start) + 1,
            "declaration_line": text.count("\n", 0, decl) + 1,
            "last_line": text.count("\n", 0, end) + 1,
            "contract_sha256": sha(text[start:brace].encode()),
            "span_sha256": sha(text[start:end].encode()),
        }
    return result


def excerpt(source, function):
    """Give the exact declaration, excluding neighbors even on a shared line."""
    text = source.read_bytes().decode("utf-8")
    bounds = declarations(text).get(function)
    if not bounds:
        raise ValueError(f"no unique top-level function {function}")
    start, decl, _, end = bounds
    if re.search(r"#\s*\[\s*(?:cfg|cfg_attr)\b", masked(text[start:decl])):
        raise ValueError(f"conditional declaration of {function}")
    return text.count("\n", 0, start) + 1, text[start:end]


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
