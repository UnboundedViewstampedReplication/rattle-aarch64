#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the contracts, theorems and typing of the library crates of a manifest with an installed kit,
and keep what a user of the exports has to know:

  python3 macos/library/verify.py PREFIX parser.crates -o report

A manifest with a `main`, an unknown dependency, an export whose type has no C declaration, or one
that assumes something of its caller (a `requires`, `unsafe` or a raw pointer) is refused before
any proof. Else `report` gets `result`, `goals.txt` with what the compiler said of the failing step,
`assumptions.txt`, the exports' C declarations and the MIR of each of the crates.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build
import cross
import proof
from proof_cache import directory

MAIN = re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+main\b", re.MULTILINE)


def declared(manifest):
    """The C declarations and names of the exports, if a C caller owes them nothing but values of
    their types."""
    units = cross.project(manifest)
    roots = [manifest.parent / root for _, root, _ in units]
    sources = sorted({path for root in roots for path in root.parent.rglob("*.rt")} | set(roots))
    texts = build.read(sources)
    for path, text in zip(sources, texts):
        if MAIN.search(text):
            raise ValueError(f"{path.name} has a `main`, and a library has none")
    header, _, names = build.declarations(sources)
    owed = [name for text in texts for assumes, name, _, _ in build.exports(text) if assumes]
    if owed:
        raise ValueError("a C caller can't be held to what these assume (a `requires`, `unsafe` or a"
                         " raw pointer): " + " ".join(owed))
    return units, header, names


def crates_of(manifest, units, share):
    need = {d for _, _, deps in units for d in deps}
    for one in reversed(cross.LIBRARY):
        if one in need:
            need.update(cross.LIBRARY[one])
    library = [(n, share / "library" / n / "src/lib.rt", deps)
               for n, deps in cross.LIBRARY.items() if n in need]
    return library + [(n, manifest.parent / root, deps) for n, root, deps in units]


def assumptions(names, crates):
    standard = [name for name, _, _ in crates if name in cross.LIBRARY]
    lines = ["Not checked by the proofs:",
             "- The host calls " + ", ".join(sorted(names)) + " with values of the parameter types.",
             "- A reference or slice from the host points to that many live values, which nothing else"
             " writes during the call, or reads if it is lent as mutable.",
             "- The compiler's code generator, the library's runtime and adapters, and the C side. No"
             " theorem covers the library file.",
             "- The logic libraries of the kit, at the hashes it lists."]
    lines += [f"- Modules that the theorems of {name} leave out: {', '.join(proof.OMITTED[name])}."
              for name in standard if name in proof.OMITTED]
    return "\n".join(lines) + "\n"


def mir(compiler, crates, work, out):
    """The MIR of each crate, from the sources and interfaces that were just checked."""
    out.mkdir()
    listed = ",".join(name for name, _, _ in crates if name in cross.LIBRARY)
    for name, source, deps in crates:
        if name in cross.LIBRARY:
            continue
        command = [compiler, "mir", "--crate-name", name, "--library-crates", listed,
                   "--output", out / f"{name}.mir", source,
                   *proof.pairs("--interface", [d + ".interface" for d in deps]),
                   *proof.pairs("--codegen-interface", [d + ".rtc" for d in deps])]
        subprocess.run(command, cwd=work, check=True, stdin=subprocess.DEVNULL)


def verify(prefix, manifest, report):
    """Fill `report`, and say whether the proofs passed."""
    share, compiler = prefix / "share/rattle", prefix / "bin/rattle-host"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        # What is checked, declared and written as MIR is this one copy.
        shutil.copytree(manifest.parent, root / "sources")
        manifest = root / "sources" / manifest.name
        units, header, names = declared(manifest)
        crates = crates_of(manifest, units, share)
        work = root / "work"
        work.mkdir()
        report.mkdir()
        (report / "exports.h").write_text("\n".join(header) + "\n")
        (report / "assumptions.txt").write_text(assumptions(names, crates))
        with open(report / "goals.txt", "w+") as said:
            sys.stderr.flush()
            kept = os.dup(2)
            os.dup2(said.fileno(), 2)
            try:
                proof.verify(compiler, share, crates, work, cache=directory(), library=True)
                passed = True
            except subprocess.CalledProcessError:
                passed = False
            finally:
                sys.stderr.flush()
                os.dup2(kept, 2)
                os.close(kept)
        if passed:
            mir(compiler, crates, work, report / "mir")
            (report / "goals.txt").write_text("")
        else:
            # The paths of the copy mean nothing once it is gone.
            text = (report / "goals.txt").read_text(errors="replace")
            (report / "goals.txt").write_text(text.replace(f"{root}/sources/", ""))
        (report / "result").write_text("passed\n" if passed else "failed\n")
        return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prefix", type=Path, help="an installed kit")
    parser.add_argument("manifest", type=Path, help="a .crates file of library crates")
    parser.add_argument("-o", "--output", type=Path, required=True, help="a directory to create")
    args = parser.parse_args()
    if args.output.exists():
        parser.exit(1, f"verify: choose a new output directory, found {args.output}\n")
    try:
        passed = verify(args.prefix.resolve(strict=True), args.manifest.resolve(strict=True),
                        args.output.absolute())
    except (OSError, ValueError) as error:
        parser.exit(1, f"verify: {error}\n")
    print(f"{'passed' if passed else 'failed, see goals.txt'}: {args.output}")
    sys.exit(0 if passed else 2)


if __name__ == "__main__":
    main()
