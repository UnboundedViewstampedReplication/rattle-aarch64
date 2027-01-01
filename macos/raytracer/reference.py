#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build examples/ray_tracer's demo and claim with rustc instead of Rattle, as an independent source of pictures.

This leaves out what only Rattle reads, as compression/rust.py does for zlib. The kernel's machine
code gives way to its body in Rattle, which every unproved ARM64 build runs too. No Rattle compiler
or library takes part, so equal pictures say that both compilers gave the program the same meaning
for these scenes. It proves nothing. `claim` renders a scene that `demo save` wrote.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import demo

sys.path.insert(0, str(demo.MAC / "compression"))
import rust

PROGRAMS = {"demo": demo.DEMO, "claim": "//examples/ray_tracer/claim"}
# std::thread::join runs its first function on a new thread. Rust's library has no such function.
SHIM = rust.SHIM + """
pub fn join<A: Send, B>(first: impl FnOnce() -> A + Send, second: impl FnOnce() -> B) -> (A, B) {
    std::thread::scope(|scope| {
        let thread = scope.spawn(first);
        let b = second();
        (thread.join().unwrap(), b)
    })
}
"""
TOKEN = re.compile(rust.TOKEN.pattern.replace("ensures|", "ensures|total_if|"), re.VERBOSE)
LEVELS = ((r"\nwhere\s+l >= \d,\s+logic l\b", ""), (r"<level l>", ""), (r", level l>", ">"))
RENAMED = {
    "core::marker::Model": "shim::Model",
    "core::simd::StdFloat": "std::simd::StdFloat",
    "std::alloc::out_of_memory()": "std::process::abort()",
    "use std::thread;": "use shim as thread;",
    "use std::io;": "use shim::io;",
    "fn main() -> u8": "fn program() -> u8",
}


def translate(text):
    out, at = [], 0
    while found := TOKEN.search(text, at):
        out.append(text[at:found.start()])
        at = found.end()
        if found["keep"]:
            out.append(found[0])
        elif found["clause"]:
            at = rust.block_end(text, at)
            if found[0].startswith(("ghost", "prove")) and text[at:at + 1] in (";", ","):
                at += 1
    text = "".join(out) + text[at:]
    for pattern, new in LEVELS:
        text = re.sub(pattern, new, text)
    for old, new in RENAMED.items():
        text = text.replace(old, new)
    return text


def build(destination, rustc="rustc"):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output folder")
    env = {**os.environ, "RUSTC_BOOTSTRAP": "1"}  # for the feature portable_simd
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        # A sum that Rattle proves in range stops the program here if it isn't.
        flags = ["--edition=2024", "-O", "-Coverflow-checks=on", "-Zcrate-attr=feature(portable_simd)",
                 "--cap-lints=allow", f"-L{work}", f"--out-dir={work}"]

        def compile_one(name, kind, source, deps):
            externs = [f"--extern={it}={work}/lib{it}.rlib" for it in deps]
            subprocess.run([rustc, *flags, f"--crate-name={name}", f"--crate-type={kind}", *externs, source],
                           env=env, check=True, stdin=subprocess.DEVNULL, timeout=600)

        (work / "shim.rs").write_text(SHIM)
        compile_one("shim", "rlib", work / "shim.rs", ())
        found = {name: it for label in PROGRAMS.values() for name, it in demo.crates(label).items()
                 if it[0].startswith("examples/")}
        for name, (package, deps, _) in found.items():
            root = demo.ROOT / package / "src"
            for source in root.rglob("*.r[st]"):
                path = work / "sources" / name / source.relative_to(root).with_suffix(".rs")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(translate(source.read_text(encoding="utf-8")), encoding="utf-8")
            main = work / "sources" / name / ("main.rs" if name in PROGRAMS else "lib.rs")
            if name == "claim":
                with main.open("a") as f:
                    f.write("fn main() { std::process::exit(program().into()) }\n")
            compile_one(name, "bin" if name in PROGRAMS else "rlib", main, ["shim", *(it for it in deps if it in found)])
        destination.mkdir()
        for name in PROGRAMS:
            (work / name).rename(destination / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="new folder for demo and claim")
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    try:
        build(args.output.absolute(), args.rustc)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"rust build: {error}\n")


if __name__ == "__main__":
    main()
