#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Relate native observations to exact build inputs and compare ordered traces."""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import macho
import validate
from compare import run
from sources import edits, functions, sha


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def dump(path, data):
    with path.open("x", encoding="utf-8") as file:
        file.write(encode(data) + "\n")


def digest(path):
    result = sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def output(*args):
    return subprocess.check_output(args, text=True, timeout=30)


def uuid(path):
    text = output("/usr/bin/dwarfdump", "--uuid", path)
    names = re.findall(r"^UUID: ([-a-fA-F0-9]+) \(arm64\)", text, re.M)
    if len(names) != 1:
        raise ValueError("expected one arm64 UUID")
    return names[0]


def build(source, folder):
    source = source.resolve(strict=True)
    if source.suffix != ".c":
        raise ValueError("native probes require one C source file")
    folder.mkdir()
    program = folder.resolve() / "program"
    before = digest(source)
    header = HERE / "observe.h"
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-g", "-O0", "-fno-inline",
                    "-fno-optimize-sibling-calls", "-I", HERE, source, "-o", program],
                   check=True, timeout=120)
    symbols = folder.resolve() / "program.dSYM/Contents/Resources/DWARF/program"
    identity = uuid(program)
    if identity != uuid(symbols) or before != digest(source):
        raise ValueError("mismatched debug information or source edited during compilation")
    manifest = {"kind": "native", "uuid": identity, "source": str(source),
                "source_sha256": before, "header_sha256": digest(header),
                "program_sha256": digest(program), "debug_sha256": digest(symbols)}
    dump(folder / "map.json", manifest)
    return manifest


def bind(source, elf, program, symbol, function, folder):
    """The caller supplies the source association. Machine bytes are checked separately."""
    source, elf, program = (p.resolve(strict=True) for p in (source, elf, program))
    if source.suffix != ".rt":
        raise ValueError("expected a Rattle source file")
    span = functions(source).get(function)
    if span is None:
        raise ValueError("no named function in this source")
    validate.check(elf, program, [symbol])
    matches = [(addr, size) for label, addr, size in validate.symbols(elf) if label == symbol]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous guest symbol")
    address, size = matches[0]
    anchor = macho.layout(program, 2)[0]["__RRO"][0]
    info = {"kind": "guest", "source": str(source), "source_sha256": digest(source),
            "program": str(program), "program_sha256": digest(program),
            "elf": str(elf), "elf_sha256": digest(elf), "symbol": symbol,
            "anchor": anchor, "address": address, "size": size, "span": span,
            "association": "caller supplied, verified machine bytes only"}
    folder.mkdir()
    dump(folder / "map.json", info)
    return info


class Mapping:
    def __init__(self, folder):
        self.info = json.loads((folder / "map.json").read_text())
        data = self.info
        self.source = Path(data["source"])
        raw = self.source.read_bytes()
        self.lines = raw.decode("utf-8").splitlines()
        self.guest = data["kind"] == "guest"
        self.program = Path(data["program"]) if self.guest else folder / "program"
        if sha(raw) != data["source_sha256"] or digest(self.program) != data["program_sha256"]:
            raise ValueError("stale source or executable")
        if self.guest:
            if digest(data["elf"]) != data["elf_sha256"]:
                raise ValueError("stale Linux executable")
            validate.check(data["elf"], self.program, [data["symbol"]])
            if macho.layout(self.program, 2)[0]["__RRO"][0] != data["anchor"]:
                raise ValueError("incorrect guest anchor")
            if (data["symbol"], data["address"], data["size"]) not in validate.symbols(data["elf"]):
                raise ValueError("incorrect guest range")
            if functions(self.source).get(data["span"]["function"]) != data["span"]:
                raise ValueError("incorrect declaration span")
        else:
            self.debug = folder / "program.dSYM/Contents/Resources/DWARF/program"
            if digest(self.debug) != data["debug_sha256"] or uuid(self.debug) != data["uuid"]:
                raise ValueError("stale debug information")
            symbols = output("/usr/bin/nm", "-n", self.program)
            self.names = {(int(addr, 16), name) for addr, name in
                          re.findall(r"^([0-9A-Fa-f]+) [tT] _(\w+)$", symbols, re.M)}
        self.cache = {}

    def resolve(self, pc, slide=0):
        at = pc - slide
        if at < 0 or at % 4 or slide < 0 or slide % 4096:
            raise ValueError("unaligned PC or invalid slide")
        d = self.info
        if self.guest:
            delta = at - d["anchor"] - d["address"]
            if not 0 <= delta < d["size"]:
                raise ValueError("address outside the selected guest symbol")
            return dict(d["span"], source=str(self.source), symbol=d["symbol"],
                        offset=delta, association=d["association"], build=d["program_sha256"])
        if at not in self.cache:
            self.cache[at] = self.native(at)
        return self.cache[at]

    def native(self, at):
        out = output("/usr/bin/dwarfdump", "--lookup=" + hex(at), self.debug)
        if "DW_TAG_subprogram" not in out:
            raise ValueError("address has no native function")
        entry = out.split("DW_TAG_subprogram", 1)[1]
        def field(name):
            match = re.search(r"DW_AT_" + name + r'\s+\(([^\n]+)\)', entry)
            if not match:
                raise ValueError("missing DWARF attribute " + name)
            return match[1].strip('"')
        low, high = int(field("low_pc"), 0), int(field("high_pc"), 0)
        name = field("name")
        line = re.search(r"Line info: file '([^']+)', line (\d+), column (\d+)", entry)
        if (not line or not low <= at < high or (low, name) not in self.names
                or Path(field("decl_file")).resolve() != self.source
                or Path(line[1]).name != self.source.name
                or not 1 <= int(line[2]) <= len(self.lines)):
            raise ValueError("address is outside the mapped source")
        return {"source": str(self.source), "line": int(line[2]), "column": int(line[3]),
                "declaration_line": int(field("decl_line")), "function": name,
                "offset": at - low, "build": self.info["program_sha256"]}

    def check_event(self, item, slide):
        here = self.resolve(item["pc"], slide)
        if here["function"] != item["function"] or here["line"] != item["line"]:
            raise ValueError("source marker disagrees with debug information")
        return here


def record(mapping, argv, path):
    if mapping.guest:
        raise ValueError("record requires the native probe")
    result = run("native probe", [str(mapping.program.resolve()), *argv], b"", 10)
    if result.status:
        raise ValueError(f"probe returned {result.status}")
    events, slide = [], None
    for row in result.stderr.decode().splitlines():
        fields = row.split("\t")
        if len(fields) != 9 or fields[0] != "rat1":
            raise ValueError("invalid probe output")
        _, index, kind, name, line, label, value, pc, shift = fields
        if (int(index) != len(events) + 1 or kind not in ("element", "value")
                or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", label)
                or slide not in (None, int(shift, 16))):
            raise ValueError("bad record sequence")
        slide = int(shift, 16)
        event = dict(index=int(index), kind=kind, function=name, line=int(line),
                     label=label, value=int(value), pc=int(pc, 16))
        mapping.check_event(event, slide)
        events.append(event)
    if not events:
        raise ValueError("no probes recorded")
    data = {"map_sha256": sha(encode(mapping.info).encode()), "events": events,
            "input_sha256": sha(encode(argv).encode()), "slide": slide, "count": len(events)}
    dump(path, {"trace": data, "sha256": sha(encode(data).encode())})
    return {"count": len(events), "slide": hex(slide), "first_pc": hex(events[0]["pc"])}


def read(path, mapping=None):
    raw = json.loads(path.read_text())
    data = raw["trace"]
    if (raw["sha256"] != sha(encode(data).encode()) or not data["events"]
            or data["count"] != len(data["events"])
            or any(e["index"] != i for i, e in enumerate(data["events"], 1))):
        raise ValueError("damaged or incomplete trace")
    if mapping:
        if data["map_sha256"] != sha(encode(mapping.info).encode()):
            raise ValueError("trace belongs to a different build")
        for item in data["events"]:
            mapping.check_event(item, data["slide"])
    return data


def first(left, right):
    a, b = read(left), read(right)
    if a["input_sha256"] != b["input_sha256"]:
        raise ValueError("the two traces used different arguments")
    def observed(row):
        return {key: row[key] for key in ("kind", "function", "label", "value")} if row else None
    for index in range(max(a["count"], b["count"])):
        x, y = [trace["events"][index] if index < trace["count"] else None for trace in (a, b)]
        if observed(x) != observed(y):
            return {"first": index + 1, "left": x, "right": y}
    return {"first": None, "count": a["count"]}


def elements(mapping, path):
    trace = read(path, mapping)
    table = {}
    for item in trace["events"]:
        if item["kind"] == "element":
            label = item["label"]
            if label in table:
                raise ValueError("multiple observed elements have this name")
            table[label] = mapping.check_event(item, trace["slide"])
    if not table:
        raise ValueError("no element observations")
    return table


def page(mapping, path, target):
    table = elements(mapping, path)
    html = ['''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trace to source</title>
<style>
body{font:17px/1.5 system-ui;color:#17233a;background:#f7f8fb;max-width:60rem;margin:5vh auto;padding:1rem}
h1{font-size:2rem;margin:0}h2{font:600 1rem/1.5 ui-monospace,monospace}
nav{display:flex;flex-wrap:wrap;gap:.6rem;margin:1.75rem 0}
a{padding:.6rem 1rem;background:#125250;color:white;text-decoration:none;border-radius:6px}
a:hover,a:focus{background:#087e70}section{display:none}section:target{display:block}
pre{background:#17233a;color:#dde8f0;padding:1rem 0;border-radius:8px;overflow:auto;line-height:1.8}
code{display:block;min-width:max-content;padding:0 1rem}b{color:#a7bacc;display:inline-block;width:4em}
.hit{background:#224d5c;color:#bcfff2}small{overflow-wrap:anywhere;color:#53617b}
</style><h1>Observed elements</h1><p>Choose an element to see its source.</p><nav>''']
    for i, name in enumerate(table):
        html.append(f'<a href="#site{i}">{escape(name)}</a>')
    html.append('</nav>')
    for i, (name, frame) in enumerate(table.items()):
        line = frame["line"]
        place = f'{mapping.source.name}:{line}:{frame["column"]}  {frame["function"]}'
        snippet = []
        for n in range(max(1, line - 3), min(len(mapping.lines), line + 3) + 1):
            css = ' class="hit"' if n == line else ''
            snippet.append(f'<code{css}><b>{n}</b>{escape(mapping.lines[n-1])}</code>')
        html.append(f'<section id="site{i}"><h2>{escape(place)}</h2><pre>{"".join(snippet)}</pre>'
                    f'<small>Build {escape(frame["build"])}</small></section>')
    html.append('</html>')
    with target.open("x", encoding="utf-8") as file:
        file.write("\n".join(html))
    return {"elements": len(table), "page": str(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    def sub(name, keys):
        cmd = commands.add_parser(name)
        for key in keys.split():
            cmd.add_argument(key, type=Path)
        return cmd
    sub("build", "source folder")
    bind_cmd = sub("bind", "source elf program folder")
    bind_cmd.add_argument("--symbol", required=True)
    bind_cmd.add_argument("--function", required=True)
    sub("record", "folder trace").add_argument("words", nargs=argparse.REMAINDER)
    pc = sub("pc", "folder")
    pc.add_argument("address", type=lambda n: int(n, 0))
    pc.add_argument("--slide", required=True, type=lambda n: int(n, 0))
    sub("element", "folder trace").add_argument("label")
    sub("page", "folder trace target")
    sub("diff", "left right")
    sub("edits", "base left right")
    a = parser.parse_args()
    if a.command == "build":
        return build(a.source, a.folder)
    if a.command == "bind":
        return bind(a.source, a.elf, a.program, a.symbol, a.function, a.folder)
    if a.command == "diff":
        return first(a.left, a.right)
    if a.command == "edits":
        return edits(a.base, a.left, a.right)
    mapping = Mapping(a.folder)
    if a.command == "record":
        return record(mapping, a.words, a.trace)
    if a.command == "pc":
        return mapping.resolve(a.address, a.slide)
    if a.command == "page":
        return page(mapping, a.trace, a.target)
    return elements(mapping, a.trace)[a.label]


if __name__ == "__main__":
    try:
        print(encode(main()))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"trace: {error}")
