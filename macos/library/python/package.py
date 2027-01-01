#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a Python package of a manifest's crates, whose exports run in Python's own process.

The output directory is the package. Its functions are the crates' safe exports without a
precondition, and its classes their `#[repr(C)]` structs."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import build
import calls


def described(spelled, types):
    """How a parameter crosses: its form, whether it is mutable, and the type of its values."""
    if found := re.fullmatch(r"&\s*(mut\s+)?\[\s*(\w+)\s*\]", spelled):
        form, mutable, kind = "slice", bool(found[1]), found[2]
    elif found := re.fullmatch(r"Option\s*<\s*&\s*(mut\s+)?(\w+)\s*>", spelled):
        form, mutable, kind = "option", bool(found[1]), found[2]
    elif found := re.fullmatch(r"&\s*(mut\s+)?(\w+)", spelled):
        form, mutable, kind = "reference", bool(found[1]), found[2]
    else:
        form, mutable, kind = "value", False, spelled
    if kind not in types or (kind == "char" and (mutable or form == "slice")):
        raise ValueError(f"no Python argument for the type {spelled!r}")
    return form, mutable, kind


def api(sources):
    """The records and functions, and why the other exports are left out."""
    texts = build.read(sources)
    types, records = dict(calls.SCALARS), []
    waiting = [(name, list(build.split(fields)))
               for text in texts for name, fields in build.STRUCT.findall(text)]
    while ready := [one for one in waiting if all(kind in types for _, kind in one[1])]:
        for name, fields in ready:
            types[name] = calls.record(name, fields, types)
            records.append((name, fields))
        waiting = [one for one in waiting if one not in ready]
    functions, signatures, left = [], {}, {}
    for text in texts:
        for assumes, name, listed, returned in build.exports(text):
            returned = returned.strip()
            try:
                if assumes:
                    raise ValueError("its caller has to meet a precondition that Python can't check")
                if returned and returned not in types:
                    raise ValueError(f"no Python result for the type {returned!r}")
                functions.append((name, [(label, *described(kind, types)) for label, kind in listed],
                                  returned))
            except ValueError as error:
                left[name] = str(error)
                continue
            signatures[name] = (f"fn {name}({', '.join(f'{label}: {kind}' for label, kind in listed)})"
                                + (f" -> {returned}" if returned else ""))
    if not functions:
        raise ValueError("no export can be called from Python")
    return types, records, functions, signatures, left


def check_layouts(header, records, types, work):
    """Have clang compare Python's layout of each record with C's."""
    lines = [f'#include "{header}"']
    for name, fields in records:
        made = types[name]
        sizes = [(f"sizeof({name})", calls.ctypes.sizeof(made)),
                 (f"_Alignof({name})", calls.ctypes.alignment(made)),
                 *((f"offsetof({name}, {label})", getattr(made, label).offset) for label, _ in fields)]
        lines += [f'_Static_assert({what} == {size}, "{what}");' for what, size in sizes]
    (work / "layouts.c").write_text("\n".join(lines) + "\n")
    subprocess.run(["/usr/bin/xcrun", "clang", "-arch", "arm64", "-fsyntax-only", work / "layouts.c"],
                   check=True)


def package(manifest, compile_command, assembly, name, output):
    if output.exists():
        raise ValueError(f"choose a new output directory, found {output}")
    roots = [manifest.parent / root for _, root, _ in build.cross.project(manifest)]
    types, records, functions, signatures, left = api(
        sorted({path for root in roots for path in root.parent.rglob("*.rt")}))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        build.library(manifest, compile_command, assembly, name, work / "out", dylib=True)
        check_layouts(work / f"out/{name}.h", records, types, work)
        library = (work / f"out/lib{name}.dylib").read_bytes()
    output.mkdir()
    (output / f"lib{name}.dylib").write_bytes(library)
    (output / "calls.py").write_bytes((HERE / "calls.py").read_bytes())
    (output / "__init__.py").write_text("from .calls import bind\nbind(globals())\n")
    (output / "api.json").write_text(json.dumps(
        {"library": f"lib{name}.dylib", "sha256": hashlib.sha256(library).hexdigest(),
         "records": records, "functions": functions, "signatures": signatures}, indent=1) + "\n")
    for export, why in left.items():
        print(f"left out: {export}: {why}", file=sys.stderr)


def main():
    parser = build.options(__doc__)
    build.run(parser, parser.parse_args(), package)


if __name__ == "__main__":
    main()
