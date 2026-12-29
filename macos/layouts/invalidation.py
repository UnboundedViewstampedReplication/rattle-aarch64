#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Time what a `rattle build --incremental` session redoes when a shared layout changes.

  python3 -B macos/layouts/invalidation.py MAC_HOSTED_RATTLE [-o report.json]

rattle-native has to lie beside the compiler. The program has one layout, `Pair<Pair<Cell>>`, which
many functions of the app use through generic functions of the crate below. Three one-line edits of
that crate follow each other: a field type inside the layout, a type that the users of the layout name
only as an unused generic argument, and a function body. Each edit changes what the program has to
print: `main` prints the users' total and the size of that argument's type. After each, the session's
program and the programs of two builds from scratch, one with the library as source and one with it
compiled beforehand, have to print the new output. The program from before the edit is the control:
its output has to be refused. So a stale layout ends the run.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "latency"))
import latency  # noqa: E402

USERS = 64
SHAPES = """use std::marker::PhantomData;
#[derive(Clone, Copy)]
pub struct Cell { pub key: u32, pub tag: u8 }
pub struct Marker { pub x: u8 }
#[derive(Clone, Copy)]
pub struct Pair<T> { pub a: T, pub b: T }
pub struct Tagged<K> { pub number: u64, pub kind: PhantomData<K> }
pub fn size<T>() -> usize { std::mem::size_of::<T>() }
pub fn second<T: Copy>(pair: &Pair<T>) -> T { pair.b }
pub fn scale(n: usize) -> usize { n.wrapping_mul(3) }
"""
# Each edit is one line, on top of the one before: what it replaces, then the bytes of `Cell`, those of
# `Marker` and the factor of `scale` after it.
ORIGINAL = (8, 1, 3)
EDITS = (
    ("field in the shared layout", ("key: u32, pub tag", "key: u64, pub tag"), (16, 1, 3)),
    ("unused generic argument", ("Marker { pub x: u8 }", "Marker { pub x: [u64; 4] }"), (16, 32, 3)),
    ("function body", ("wrapping_mul(3)", "wrapping_mul(5)"), (16, 32, 5)),
)


def app():
    lines = ["use std::marker::PhantomData;", "use shapes::{Cell, Marker, Pair, Tagged, scale, second, size};"]
    for i in range(USERS):
        lines += [
            "#[inline(never)]",
            f"fn user{i}() -> usize {{",
            f"    let low = Pair {{ a: Cell {{ key: 1, tag: 2 }}, b: Cell {{ key: 3, tag: 4 }} }};",
            f"    let high = Pair {{ a: Cell {{ key: 5, tag: 6 }}, b: Cell {{ key: {i}, tag: 8 }} }};",
            "    let last = second(&second(&Pair { a: low, b: high }));",
            f"    let tagged: Tagged<Marker> = Tagged {{ number: {i}, kind: PhantomData }};",
            "    size::<Pair<Pair<Cell>>>() + last.key as usize + last.tag as usize",
            "        + tagged.number as usize + size::<Tagged<Marker>>()",
            "}",
        ]
    lines += ["fn main() {", "    let mut total = 0usize;"]
    lines += [f"    total = total.wrapping_add(user{i}());" for i in range(USERS)]
    lines += ['    println!("{} {}", scale(total), size::<Marker>());', "}"]
    return "\n".join(lines) + "\n"


def expected(cell, marker, factor):
    # A user adds the layout's size, the last key and its tag of 8, its number and `Tagged<Marker>`'s 8.
    return f"{factor * sum(4 * cell + i + 8 + i + 8 for i in range(USERS))} {marker}\n".encode()


class Tools(latency.Tools):
    """What a session and a build from scratch need: the library stays source."""

    def __init__(self, compiler, work):
        self.compiler, self.library, self.work, self.made = compiler, ROOT / "rattle/library", work, 0
        self.clock, self.prefix = latency.Clock(), compiler.parent.parent
        self.lib = work / "lib"
        self.lib.mkdir()


def compile_library(tools):
    """Compile the library once, under the names that `rattle build` looks for."""
    for level in latency.LEVELS:
        tools.build_library(level, tools.lib)
    for name in latency.cross.LIBRARY:
        for new, old in zip(latency.cached.KINDS, ("rti", "rtc", "rto")):
            os.link(tools.lib / f"{name}.{old}", tools.lib / f"{name}.{new}")


class Project:
    def __init__(self, work):
        self.paths = {"shapes": work / "shapes/lib.rs", "app": work / "app/main.rs"}
        for path in self.paths.values():
            path.parent.mkdir(parents=True)
        self.paths["app"].write_text(app())

    def crates(self):
        return [("shapes", self.paths["shapes"], ["core", "std"]),
                ("app", self.paths["app"], ["core", "std", "shapes"])]


def timed(tools, way):
    load = os.getloadavg()[0]
    cpu, start = tools.clock.now(), time.perf_counter()
    built = way.build(None)
    cost = {"wall_s": round(time.perf_counter() - start, 3), "cpu_s": round(tools.clock.now() - cpu, 3),
            "load": round(load, 1)}
    return built, cost


def accepts(found, wanted):
    return found == wanted


def checked(tools, way, built, wanted, what):
    """Run the program and give its output, which has to be the wanted one."""
    found = latency.run([way.link(built)], tools.work)
    latency.require(accepts(found, wanted), f"{what}: it prints {found!r}, not {wanted!r}")
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="a hosted Mac compiler of this checkout's sources")
    parser.add_argument("-o", "--output", type=Path, help="also write the report to this file")
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory(prefix="rattle-invalidation-") as tmp:
        work = Path(tmp).resolve()
        tools = Tools(args.compiler.resolve(strict=True), work)
        compile_library(tools)
        for level in latency.LEVELS:
            folder = work / level
            project = Project(folder)
            text = SHAPES
            project.paths["shapes"].write_text(text)
            session = latency.Session(tools, project, "source", level)
            session.start()
            try:
                built, cost = timed(tools, session)
                before = checked(tools, session, built, expected(*ORIGINAL), f"{level}, the session's first build")
                rows.append({"level": level, "edit": "none, the first build", "session": cost})
                for name, (old, new), sizes in EDITS:
                    latency.require(text.count(old) == 1, f"the edit of {name} isn't one place")
                    text = text.replace(old, new)
                    project.paths["shapes"].write_text(text)
                    wanted = expected(*sizes)
                    latency.require(not accepts(before, wanted),
                                    f"{level}, {name}: the control, the output from before the edit, is accepted")
                    row = {"level": level, "edit": name}
                    built, row["session"] = timed(tools, session)
                    before = checked(tools, session, built, wanted, f"{level}, {name}, the session")
                    for key, library in (("from_source", "source"), ("library_compiled", "prebuilt")):
                        whole = latency.Whole(tools, project, library, level)
                        built, row[key] = timed(tools, whole)
                        checked(tools, whole, built, wanted, f"{level}, {name}, {key}")
                    rows.append(row)
                    print(json.dumps(row), flush=True)
            finally:
                session.end()
    if args.output:
        report = {"machine": f"{platform.machine()}, macOS {platform.mac_ver()[0]}",
                  "cpus": os.cpu_count(), "rows": rows}
        args.output.write_text(json.dumps(report, indent=1) + "\n")
    print(f"PASS: {len(latency.LEVELS) * len(EDITS)} edits, each program prints what its sources say, and each "
          "output from before the edit is refused")


if __name__ == "__main__":
    main()
