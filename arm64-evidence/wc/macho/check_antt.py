#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check .antt files on the Mac with the kit's rattle-host, as the specs/ and proofs/ of empty crates.

usage: check_antt.py --kit PREFIX FOLDER [--on [NAME=]FOLDER ...] [--rename LIB=CRATE ...] [--keep]

FOLDER holds specs/, lemmas/ and/or proofs/, or just .antt files, which are then specs. A missing
Lib.antt is written. --on puts model crates under it, in the order given, each on the ones before.
A crate's name is its folder's, or NAME. In it a module is Rattle.NAME.specs.M; --rename Darwin=wc
turns `Darwin.` into `Rattle.wc.specs.` in copies of the files. No program is compiled and nothing
is trusted beyond the kit. Exit 0: all checked. 1: refused (the checker's message is above).
PREFIX is an installed kit, such as 0.3.2.
"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

KIT = None  # the installed kit, from --kit


def checked(crates, work):
    """interface, contracts, theorem and typing for each crate, as the kit's proof.py runs them."""
    share = KIT / "share/rattle"
    names = [n for n, _ in crates]
    options = ["--logic-hashes", str(share / "logic/hashes")]
    for line in (share / "logic/hashes").read_text().splitlines():
        logic = line.split()[0]
        options += ["--logic", f"{logic}={share / 'logic' / logic}"]

    def step(action, name, output, *args):
        print(f"check_antt: {action} {name}", flush=True)
        subprocess.run([str(KIT / "bin/rattle-host"), action, "--crate-name", name, "--threads", "5",
                        "--output", output, "--library-crates", "core", *args],
                       cwd=work, check=True, stdin=subprocess.DEVNULL)

    step("logic", names[-1], "checked", *options)
    options += ["--checked-logic", "checked"]
    for index, (name, crate) in enumerate(crates):
        below = names[:index]
        faces = [w for d in below for w in ("--interface", d + ".interface")]
        codegen = [w for d in below for w in ("--codegen-interface", d + ".rtc")]
        read = [w for d in below for w in ("--contracts", d + ".contracts")]
        source = str(crate / "lib.rt")
        step("interface", name, name + ".interface", source, *faces, *codegen,
             "--codegen-output", name + ".rtc")
        inputs = [source, *faces, *codegen, *options, *read]
        step("contracts", name, name + ".contracts", *inputs, *antt(crate / "specs"))
        step("theorem", name, name + ".theorem", *inputs, "--contracts", name + ".contracts",
             *antt(crate / "proofs" if (crate / "proofs").is_dir() else None))
        step("typing", name, name + ".typing", name + ".theorem", *options, *read,
             "--contracts", name + ".contracts")


def antt(root):
    """--antt arguments for one folder. With no proofs, the kit's empty Lib.antt."""
    if root is None:
        return ["--antt", f"Lib.antt={KIT / 'share/rattle/host/Lib.antt'}"]
    return [w for p in sorted(root.rglob("*.antt"))
            for w in ("--antt", f"{p.relative_to(root).as_posix()}={p}")]


def copied(source, target, renames):
    """Copy one crate's files into `target`/{specs,proofs}, renamed, each with a Lib.antt."""
    # By exact name: a library's own `Proofs/` is not `proofs/`, though a Mac's disk says it is.
    here = {p.name for p in source.iterdir() if p.is_dir()}
    parts = [p for p in ("specs", "lemmas", "proofs") if p in here]
    pairs = [(source / p, p) for p in parts] or [(source, "specs")]
    for folder, part in pairs:
        for path in sorted(folder.rglob("*.antt")):
            text = path.read_text(encoding="utf-8")
            for library, crate in renames:
                head = rf"(^|[^A-Za-z0-9_.])(?:package\.)?{re.escape(library)}\."
                text = re.sub(head, rf"\1Rattle.{crate}.specs.", text, flags=re.M)
            out = target / part / path.relative_to(folder)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
    for part in ("specs", "proofs"):
        root = target / part
        if root.is_dir() and not (root / "Lib.antt").exists():
            names = sorted({p.stem for p in root.glob("*.antt")}
                           | {p.name for p in root.iterdir() if p.is_dir()})
            (root / "Lib.antt").write_text("".join(f"pub mod {n}\n" for n in names))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder")
    parser.add_argument("--kit", required=True, type=Path)
    parser.add_argument("--on", action="append", default=[], metavar="[NAME=]FOLDER")
    parser.add_argument("--rename", action="append", default=[], metavar="LIB=CRATE")
    parser.add_argument("--keep", action="store_true", help="leave the work folder, print its path")
    args = parser.parse_args()
    global KIT
    KIT = args.kit.resolve(strict=True)
    renames = [tuple(r.split("=", 1)) for r in args.rename]
    work = Path(tempfile.mkdtemp(prefix="check_antt.")).resolve()
    (work / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
    try:
        (work / "core").mkdir()
        (work / "core/lib.rt").write_text((work / "core.rt").read_text())
        (work / "core/specs").mkdir()
        (work / "core/specs/Lib.antt").write_text("")
        crates = [("core", work / "core")]
        for item in [*args.on, args.folder]:
            name, _, folder = item.rpartition("=")
            folder = Path(folder).resolve(strict=True)
            name = name or re.sub(r"\W", "_", folder.name)
            crate = work / name
            copied(folder, crate, renames)
            (crate / "lib.rt").write_text("")
            crates.append((name, crate))
        out = work / "out"
        out.mkdir()
        checked(crates, out)
        print("check_antt: CHECKED", ", ".join(n for n, _ in crates[1:]))
        return 0
    except subprocess.CalledProcessError as error:
        print(f"check_antt: REFUSED at {error.cmd[1]} {error.cmd[3]}")
        return 1
    finally:
        if args.keep:
            print("check_antt: work folder", work)
        else:
            shutil.rmtree(work)


if __name__ == "__main__":
    sys.exit(main())
