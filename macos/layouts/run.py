#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Measure what nested and repeated generic layouts cost a hosted Mac compiler.

  python3 -B macos/layouts/run.py MAC_HOSTED_RATTLE [-o results.json]

Each case is a generated program that prints the sum of its types' sizes, which is checked. The
times are of one run on a busy machine, with the load beside them. They are no benchmark.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "macos"))
import cross  # noqa: E402

LEVELS = ("--quick", "--baseline", "-O3")
DEPTHS = (8, 32, 128, 256, 512, 1024, 2048, 4096)
COUNT = 256
TOO_DEEP = "--max-type-depth"


def deep(depth):
    """One type nested `depth` times, each level adding four bytes with its padding."""
    lines = ["pub struct Wrap<T> { inner: T, tag: u8 }", "type T0 = u32;"]
    lines += [f"type T{i} = Wrap<T{i - 1}>;" for i in range(1, depth + 1)]
    lines += ["fn main() {", f'    println!("{{}}", std::mem::size_of::<T{depth}>());', "}"]
    return "\n".join(lines) + "\n", 4 + 4 * depth


def many(count, kind):
    """`count` functions that each need one layout: the same one, one of their own, or one of a
    generic type whose argument it doesn't use."""
    lines = ["use std::marker::PhantomData;", "pub struct Pair<T> { a: T, b: T }",
             "pub struct Unused<T> { number: u64, kind: PhantomData<T> }"]
    for i in range(count):
        of = {"same": "Pair<Pair<u64>>", "distinct": f"Pair<Pair<S{i}>>", "unused": f"Unused<S{i}>"}[kind]
        lines += [f"pub struct S{i} {{ x: u64 }}",
                  f"#[inline(never)]\nfn size{i}() -> usize {{ std::mem::size_of::<{of}>() }}"]
    lines += ["fn main() {", "    let mut total = 0usize;"]
    lines += [f"    total = total.wrapping_add(size{i}());" for i in range(count)]
    lines += ['    println!("{}", total);', "}"]
    return "\n".join(lines) + "\n", count * (8 if kind == "unused" else 32)


def named(depth):
    """The same nesting written out as `depth` structs, with no generic type."""
    lines = ["pub struct N0 { inner: u32 }"]
    lines += [f"pub struct N{i} {{ inner: N{i - 1}, tag: u8 }}" for i in range(1, depth + 1)]
    lines += ["fn main() {", f'    println!("{{}}", std::mem::size_of::<N{depth}>());', "}"]
    return "\n".join(lines) + "\n", None


def recursive():
    """A type that holds itself by value has no layout: the compiler has to refuse it."""
    return "pub struct Held<T> { next: T }\npub struct Endless { held: Held<Endless> }\n" \
           "fn main() {\n    println!(\"{}\", std::mem::size_of::<Endless>());\n}\n"


def fail(message):
    print("FAIL:", message)
    sys.exit(1)


class Compiler:
    def __init__(self, path, work):
        self.path, self.work, self.number = path, work, 0
        lib = ROOT / "rattle/library"
        self.library = [f"{n}=" + ",".join([str(lib / n / "src/lib.rt"), *deps])
                        for n, deps in cross.LIBRARY.items()]

    def build(self, source, level, extra=()):
        """Build the source. Give what the compiler said, its status, its cost and the program."""
        self.number += 1
        folder = self.work / str(self.number)
        folder.mkdir()
        (folder / "app.rt").write_text(source)
        flags = [] if level == "--quick" else [level]
        command = ["/usr/bin/time", "-l", self.path, "build", "--unproved", "--target", "aarch64-macos",
                   *flags, *extra, "--library-crates", ",".join(cross.LIBRARY), "--crate-name", "app",
                   "--output", folder / "app", *self.library, f"app={folder / 'app.rt'},core,std"]
        load = os.getloadavg()[0]
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=600)
        said = done.stderr
        times = re.search(r"([\d.]+) real\s+([\d.]+) user\s+([\d.]+) sys", said)
        memory = re.search(r"(\d+)\s+maximum resident set size", said)
        if not times or not memory:
            fail(f"no measurement\n{said[-2000:]}")
        cost = {"wall_s": float(times[1]), "cpu_s": round(float(times[2]) + float(times[3]), 2),
                "peak_rss_mb": int(memory[1]) >> 20, "load": round(load, 1)}
        return done.returncode, said[:times.start()], cost, folder / "app"

    def measure(self, name, program, level, extra=(), aborts=False):
        source, expected = program
        status, said, cost, built = self.build(source, level, extra)
        row = {"case": name, "level": level, "status": status, **cost}
        if level == "-O3":
            # O3 says in notes what it left unoptimized.
            row["fallback_notes"] = [l for l in said.splitlines()
                                     if re.search(r"O3 declined|tr(y|ies) failed|failed a check", l)]
        if status == 0:
            # The compiler writes assembly for the Mac, which Apple's tools link. That isn't timed.
            program = built.with_name("program")
            subprocess.run(["/bin/sh", cross.LINK, built, program], check=True, capture_output=True)
            ran = subprocess.run([program], capture_output=True, text=True, timeout=60)
            # An abort for a layout past the limit is a trap, -5, with nothing printed.
            wanted = (-5, "") if aborts else (0, f"{expected}\n")
            if (ran.returncode, ran.stdout) != wanted:
                fail(f"{name} {level}: the program ended with {ran.returncode} and printed "
                     f"{ran.stdout!r}, not {wanted}")
            if aborts:
                row["run"] = "aborts"
        else:
            row["error"] = next((l for l in said.splitlines() if l.startswith("error")), said[:300])
            # A signal, or no error at all: a crash, which is a finding.
            row["crashed"] = status < 0 or status > 2 or not row["error"].startswith("error")
        print(json.dumps(row), flush=True)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="a hosted Mac compiler of this checkout's sources")
    parser.add_argument("-o", "--output", type=Path, help="also write the rows to this file")
    args = parser.parse_args()
    compiler_path = args.compiler.resolve(strict=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="rattle-layouts-") as tmp:
        compiler = Compiler(compiler_path, Path(tmp).resolve())
        for level in LEVELS:
            for depth in DEPTHS:
                # The default limit is 128 levels, so a deeper case raises it.
                extra = [TOO_DEEP, str(depth + 64)] if depth >= 128 else []
                rows.append(compiler.measure(f"deep {depth}", deep(depth), level, extra))
                if rows[-1]["status"]:
                    break
            # The reference says that generic code which lays out a deeper type aborts as it
            # runs, and that the build succeeds. A type with no generic type is refused.
            rows.append(compiler.measure("deep 256, default limit", deep(256), level, aborts=True))
            if rows[-1]["status"]:
                fail(f"deep 256, default limit {level}: the build failed")
            rows.append(compiler.measure("named 256, default limit", named(256), level))
            if "nests too deeply" not in rows[-1].get("error", ""):
                fail(f"named 256, default limit {level}: not refused for its depth")
            for kind in ("same", "distinct", "unused"):
                rows.append(compiler.measure(f"{kind} {COUNT}", many(COUNT, kind), level))
        rows.append(compiler.measure("recursive (control)", (recursive(), None), "--quick"))
        if rows[-1]["status"] == 0:
            fail("the recursive type was not refused")
        for count in (COUNT,):
            for kind in ("same", "distinct"):
                rows.append(compiler.measure(f"{kind} {count} no fallback", many(count, kind), "-O3",
                                             ["--no-fallback"]))
    if args.output:
        report = {"machine": f"{platform.machine()}, macOS {platform.mac_ver()[0]}",
                  "cpus": os.cpu_count(), "rows": rows}
        args.output.write_text(json.dumps(report, indent=1) + "\n")
    crashed = [r for r in rows if r.get("crashed")]
    if crashed:
        fail(f"{len(crashed)} cases crashed: {[(r['case'], r['level']) for r in crashed]}")
    print(f"PASS: {len(rows)} rows, no crash")


if __name__ == "__main__":
    main()
