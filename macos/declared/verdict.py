#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/declared/verdict.py KIT [--cache DIR]: check the program of assuming/ with a verdict
that takes its C functions' contracts as axioms, build it, run it, and see what is refused.

KIT has the hosted compiler of this checkout. The verdict is conditional: nothing checks the contracts,
and no theorem covers the adapters, the assembly or the link. A test, not a proof."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / "package/dev/host")]
import cross  # noqa: E402
from proof import verify  # noqa: E402

LINK = HERE.parents[1] / "rattle/compiler/backend/aarch64/macos/link.sh"
CONDITIONAL = "this verdict is conditional: the program's MIR keeps `main`'s contract if these axioms hold"
EXPECTED = ["1004000000197", "true false false false", "12345678"]
# The accepted program with one edit each.
FALSE_CONTRACT = (
    ("d: u64) -> u64;", "d: u64) -> u64\n        ensures { result ≡ 0 };"),
    ("#[unconfined]\nfn main() {", "fn sum() -> u64\n    ensures { result ≡ 0 }\n{\n"
     "    declared_widths(200, -3, 4000000000, 1000000000000)\n}\n\n#[unconfined]\nfn main() {"),
    ("println!(\"{}\", declared_widths(200, -3, 4000000000, 1000000000000));", "println!(\"{}\", sum());"),
)
WRONG_BODY = (("ensures { result ≡ false }", "ensures { result ≡ true }"),)
THREAD = (("    println!(\"{}\", getpgid(0));",
           "    let other = std::thread::spawn(|| getpgid(0));\n    println!(\"{}\", other.join());"),)


def verdict(kit, folder, cache, name, edits, source=None, options=()):
    """The conditional verdict of assuming/ with these edits: its assembly, or None, and what it said."""
    project = folder / name
    shutil.copytree(HERE / "assuming", project)
    main_rt = project / "src/main.rt"
    if source:
        shutil.copyfile(source, main_rt)
    text = main_rt.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(f"FAIL: {name}: the edit's text is gone")
        text = text.replace(old, new)
    main_rt.write_text(text)
    done = subprocess.run([sys.executable, "-B", __file__, kit, "--one", project, folder / f"{name}-work",
                           *(["--cache", cache] if cache else []), *(f"--option={o}" for o in options)],
                          capture_output=True, text=True)
    out = folder / f"{name}-work/assuming.out"
    return (out if done.returncode == 0 and out.exists() else None), done.stderr


def one(kit, project, work, cache, options=()):
    library = kit / "share/rattle/library"
    units = cross.project(project / "app.crates")
    need = {d for _, _, deps in units for d in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    crates = [(n, library / n / "src/lib.rt", ds) for n, ds in cross.LIBRARY.items() if n in need]
    crates.extend((n, project / path, ds) for n, path, ds in units)
    work.mkdir()
    verify(kit / "bin/rattle-host", kit / "share/rattle", crates, work, cache=cache,
           assuming=["--target", "aarch64-macos", *(options or ["--baseline"]), "--axiom", "app"])


def linked(assembly, program, callee):
    done = subprocess.run(["/bin/sh", LINK, assembly, program], capture_output=True, text=True,
                          env={**os.environ, "RATTLE_OBJECTS": str(callee)})
    if done.returncode:
        sys.exit(f"FAIL: the link:\n{done.stderr}")


def ran(program):
    child = subprocess.Popen([program], stdout=subprocess.PIPE, text=True, process_group=0)
    system = str(os.getpgid(child.pid))
    said = child.communicate(timeout=60)[0].splitlines()
    if (child.returncode, said) != (0, [system, *EXPECTED]):
        sys.exit(f"FAIL: status {child.returncode}, printed {said}; the system's group is {system}")
    return system


def check(kit, cache):
    print(f"macOS {platform.mac_ver()[0]}, {platform.machine()}")
    sliced = [n for n in cross.LIBRARY if "sliced = True" in (kit / "share/rattle/library" / n / "BUILD.bazel").read_text()]
    print(f"library theorems sliced, as the release's rules say: {', '.join(sliced)}")
    with tempfile.TemporaryDirectory(prefix="rattle-assuming-") as tmp:
        folder = Path(tmp).resolve()
        callee = folder / "callee.o"
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-O1", "-Wall", "-Werror",
                        "-c", HERE / "callee.c", "-o", callee], check=True)
        print("level: --baseline. mac_declared_built is about that build's image. A dev verdict, without "
              "--baseline, builds through build/specializing and isn't covered; nor is a `build` without a verdict.")
        programs = []
        for name, edits, names in (("accepted", (), ("declared_both",)),
                                   ("false", FALSE_CONTRACT, ("declared_both", "declared_widths"))):
            assembly, said = verdict(kit, folder, cache, name, edits)
            if not assembly:
                sys.exit(f"FAIL: {name}: no verdict:\n{said.split('Traceback')[0][-3000:]}")
            if CONDITIONAL not in said or any(f"axiom app::{n}," not in said for n in names):
                sys.exit(f"FAIL: {name}: not said to be conditional on {names}:\n{said[-3000:]}")
            programs.append(folder / f"{name}-program")
            linked(assembly, programs[-1], callee)
            group = ran(programs[-1])
            print(f"{name}: a conditional verdict that names {', '.join(names)}; the program printed group {group}"
                  + (f" and the sum {EXPECTED[0]}, which a false contract says is 0" if edits else ""))
        for name, edits, wanted in (("body", WRONG_BODY, "neither"), ("thread", THREAD, "second thread")):
            assembly, said = verdict(kit, folder, cache, name, edits)
            if assembly or wanted not in said or CONDITIONAL in said:
                sys.exit(f"FAIL: {name} was not refused with {wanted!r}:\n{said[-3000:]}")
            print(f"control: refused: {[line for line in said.splitlines() if line.startswith('error')][:1]}")
        ordinary = folder / "ordinary"
        subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py", kit, HERE / "main.rt",
                        "-o", ordinary], check=True, env={**os.environ, "RATTLE_OBJECTS": str(callee)})
        subprocess.run([sys.executable, "-B", HERE / "words.py", ordinary, programs[0]], check=True)
    print("PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    parser.add_argument("--one", nargs=2, type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--option", action="append", default=[], help=argparse.SUPPRESS)
    args = parser.parse_args()
    kit, cache = args.kit.resolve(), args.cache and args.cache.resolve()
    if args.one:
        one(kit, *args.one, cache, args.option)
    else:
        check(kit, cache)


if __name__ == "__main__":
    main()
