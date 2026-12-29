#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The MIR that the verdict accepts for five programs, on whichever host runs this.

  mir.py run SOURCE COMPILER LOGIC OUT [PROGRAM...]   prove each program and keep the verdict's MIR
  mir.py logic SOURCE OUT                             lay out SOURCE's logic libraries (on Linux)
  mir.py compare NAME=OUT...                   compare the records of several hosts; fails unless all are equal

SOURCE is the checkout that COMPILER was built from, which gives the programs, the library and the logic. The
steps are those of macos/package/dev/host/proof.py of this checkout. The sources are laid out alike in every work folder and
named by paths relative to it, so that no host's own paths reach the MIR. LOGIC is a folder with `hashes` and one
folder of `.antt` files per library.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "macos/package/dev/host"), str(ROOT / "macos")]

# Each program's crates, the dependencies first: the name, the package below rattle/tests, the root below the
# package, and the crates that it names. std stands for the standard library.
PROGRAMS = {
    "hello": [("hello", "programs/hello", "src/main.rt", ["std"])],
    "cat": [("cat", "programs/cat", "src/main.rt", ["std"])],
    "solve": [("roots", "programs/quadratic/roots", "src/lib.rt", ["std"]),
              ("solve", "programs/quadratic/solve", "src/main.rt", ["std", "roots"])],
    "bank": [("bank", "programs/keyed/bank", "src/main.rt", ["std"])],
    "closure": [("closure_bounds", "dialect/closure_bounds", "src/main.rt", ["std"])],
}


def lay_out(rattle, work, logic, program):
    share = work / "share"
    share.mkdir(parents=True)
    shutil.copytree(logic, share / "logic")
    shutil.copytree(rattle / "library", share / "library")
    (share / "host").mkdir()
    shutil.copyfile(ROOT / "macos/package/dev/host/Lib.antt", share / "host/Lib.antt")
    for name, package, _, _ in PROGRAMS[program]:
        source = rattle / "tests" / package
        for part in ("src", "specs", "lemmas", "proofs"):
            if (source / part).is_dir():
                shutil.copytree(source / part, work / name / part)


def run(args):
    import cross
    import proof
    args.out.mkdir(parents=True, exist_ok=True)
    out, compiler, logic = args.out.resolve(), args.compiler.resolve(), args.logic.resolve()
    if not compiler.with_name("antt-core").exists():
        # The cache's key names a checker beside the compiler. A Linux build has none, and no step here runs one.
        (out / "tools").mkdir(exist_ok=True)
        shutil.copy2(compiler, out / "tools" / compiler.name)
        (out / "tools/antt-core").touch()
        compiler = out / "tools" / compiler.name
    record = {"host": f"{platform.system()} {platform.machine()}", "programs": {}}
    for program in args.programs or PROGRAMS:
        work = out / "work" / program
        lay_out(args.source.resolve() / "rattle", work, logic, program)
        (out / "cache").mkdir(exist_ok=True)
        crates = [(it, Path("share/library") / it / "src/lib.rt", below) for it, below in cross.LIBRARY.items()]
        crates += [(name, Path(name) / root, ["core", *deps]) for name, _, root, deps in PROGRAMS[program]]
        before = Path.cwd()
        os.chdir(work)
        try:
            # The library's crates are checked once, for every program.
            mir = proof.verify(compiler, Path("share"), crates, work, cache=out / "cache")
        except (subprocess.CalledProcessError, ValueError) as error:
            record["programs"][program] = {"failed": str(error)[-500:]}
            continue
        finally:
            os.chdir(before)
        (out / f"{program}.mir").write_bytes(mir)
        axioms = work / "program.mir.axioms"
        record["programs"][program] = {"sha256": hashlib.sha256(mir).hexdigest(), "bytes": len(mir),
                                       "axioms": axioms.read_text() if axioms.exists() else ""}
        print(program, record["programs"][program], flush=True)
        (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    failed = [name for name, it in record["programs"].items() if "failed" in it]
    if failed:
        sys.exit(f"no verdict for {', '.join(failed)}")


def logic(args):
    """The logic libraries of a kit, from this checkout, as macos/package/dev/host/inputs.py stages them."""
    import inputs
    source = args.source.resolve()
    rattle = source / "rattle"
    script = """set -euo pipefail; source bootstrap/steps.sh
        mkdir -p build/compiler/proving/logic-hashes/src
        hash_logic | compiler/proving/logic-hashes/quote.sh > build/compiler/proving/logic-hashes/src/lib.rt"""
    subprocess.run(["bash", "-c", script], cwd=rattle, check=True)
    hashes = (rattle / inputs.HASHES).read_bytes()
    out = args.out.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        inputs.logic(out, source, rattle, {inputs.HASHES: inputs.digest(hashes)}, Path(tmp).resolve())


def compare(args):
    hosts = dict(word.split("=", 1) for word in args.hosts)
    records = {name: json.loads((Path(out) / "record.json").read_text())["programs"] for name, out in hosts.items()}
    for name, record in records.items():
        # The files themselves are compared, not the digests that each run noted.
        for program, it in record.items():
            if "sha256" in it:
                data = (Path(hosts[name]) / f"{program}.mir").read_bytes()
                it |= {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    print("program", *records, sep="\t")
    apart = []
    for program in PROGRAMS:
        rows = [record.get(program, {"failed": "not run"}) for record in records.values()]
        print(program, *(f"{it['bytes']} {it['sha256'][:16]}" if "sha256" in it else "failed" for it in rows), sep="\t")
        if not all("sha256" in it for it in rows) or len({it["sha256"] for it in rows}) != 1:
            apart.append(program)
    if apart:
        sys.exit(f"not the same on every host: {', '.join(apart)}")
    print(f"the same bytes on {len(records)} hosts for {len(PROGRAMS)} programs")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="do", required=True)
    command = commands.add_parser("run")
    for word in ("source", "compiler", "logic", "out"):
        command.add_argument(word, type=Path)
    command.add_argument("programs", nargs="*")
    command = commands.add_parser("logic")
    for word in ("source", "out"):
        command.add_argument(word, type=Path)
    commands.add_parser("compare").add_argument("hosts", nargs="+")
    args = parser.parse_args()
    {"run": run, "logic": logic, "compare": compare}[args.do](args)


if __name__ == "__main__":
    main()
