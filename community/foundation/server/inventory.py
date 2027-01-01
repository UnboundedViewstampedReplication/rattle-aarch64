#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""List the Foundation server test inventory from the pinned checkout, including the unwind case."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


def item_id(name):
    """Match Rattle's ItemId::root/child by terminating each name component with byte 255."""
    data = b"\xff".join(part.encode("utf-8") for part in name.split("::")) + b"\xff"
    fingerprint = 14695981039346656037
    for octet in data:
        fingerprint = (fingerprint ^ octet) * 1099511628211 % (1 << 64)
    return format(fingerprint, "016x")


def locations(root):
    # The server's inline test modules start and end at column zero.
    # Refuse a new structure rather than silently computing a different ID.
    for source in sorted(root.rglob("*.rs")):
        path = source.relative_to(root).with_suffix("").parts
        parts = ("server",) if path == ("lib",) else ("server", *path)
        lines = source.read_text(encoding="utf-8").splitlines()
        nested = ()
        for index, line in enumerate(lines):
            module = re.fullmatch(r"(\s*)mod (\w+) \{", line)
            if module:
                if module[1] or nested:
                    raise ValueError(f"nested inline module at {source}:{index + 1}")
                nested = (module[2],)
            elif line == "}":
                nested = ()
            elif line.strip() == "#[test]":
                signature = index + 1 < len(lines) and re.match(r"\s*fn ([a-zA-Z0-9_]+)\(", lines[index + 1])
                if not signature or line.startswith(" ") != bool(nested):
                    raise ValueError(f"unrecognized test at {source}:{index + 1}")
                yield "::".join((*parts, *nested, signature[1])), lines, index


def names(root):
    return (name for name, _, _ in locations(root))


def inventory():
    script = Path("stack/rattle.sh").read_text(encoding="utf-8")
    abort = set(re.findall(r'"(server::[^"|]+)\|a panic aborts the process', script))
    rows = []
    for name in sorted(names(Path("stack/server/src"))):
        kind = "ordinary"
        if name in abort:
            kind = "abort"
        elif name.startswith("server::tests::h2::memory::"):
            kind = "unwind"
        rows.append({"name": name, "id": item_id(name), "kind": kind})
    counts = Counter(row["kind"] for row in rows)
    if counts != {"ordinary": 150, "abort": 6, "unwind": 1} or len(abort) != 6:
        raise ValueError(f"unexpected server test inventory {counts}")
    for field in ("name", "id"):
        if len({row[field] for row in rows}) != len(rows):
            raise ValueError(f"duplicate server test {field}")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", metavar="OUT", type=Path)
    output = parser.parse_args().out
    rows = inventory()
    output.mkdir(parents=True, exist_ok=True)
    (output / "inventory.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} server tests, 150 ordinary, 6 expected aborts, 1 unwind only")
