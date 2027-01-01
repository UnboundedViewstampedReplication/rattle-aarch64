#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Preview a plain .crates project, then optionally build and run a private copy."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


def plan(manifest):
    """Describe foreign rows too, but never silently omit them from a build."""
    if manifest.suffix != ".crates" or manifest.is_symlink():
        raise ValueError("expected a regular .crates manifest")
    rows, errors = [], []
    known = set("core os access global alloc heap std".split())
    for line, text in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        where = f"{manifest.name}:{line}"
        try:
            words = shlex.split(text, comments=True)
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
        if not words:
            continue
        if len(words) < 2:
            raise ValueError(f"{where}: expected NAME ROOT [DEPENDENCIES...]")
        name, root, *args = words
        foreign = root.startswith(("c:", "rust:"))
        row = dict(line=line, name=name, root=root, features=[], flags=[], dependencies=[])
        rows.append(row)
        if (not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name)
                or name in known or name in {"_", "crate", "self", "Self", "super", "extern"}):
            errors.append(f"{where}: duplicate or invalid crate name {name!r}")
        if foreign:
            errors.append(f"{where}: {root!r} requires foreign linking, outside the checked driver")
        else:
            p = Path(root)
            if (p.is_absolute() or ".." in p.parts or p.suffix not in (".rt", ".rs")
                    or not (manifest.parent / p).is_file()
                    or manifest.parent not in (manifest.parent / p).resolve().parents):
                errors.append(f"{where}: expected a local .rt or .rs root, got {root!r}")
        for arg in args:
            if root.startswith("c:") and arg.endswith(".c") and "=" not in arg:
                row.setdefault("additional_roots", []).append(arg)
                continue
            if arg.startswith("features="):
                row["features"].extend(arg[9:].split(","))
            elif "=" in arg or arg.startswith("-") or arg == "no-default-features":
                row["flags"].append(arg)
            else:
                if not foreign and (arg not in known or arg in row["dependencies"]):
                    errors.append(f"{where}: unknown or repeated dependency {arg!r}")
                row["dependencies"].append(arg)
                continue
            if not foreign:
                errors.append(f"{where}: unsupported directive {arg!r} for a Rattle root")
        if not foreign and "core" not in row["dependencies"]:
            row["dependencies"].insert(0, "core")
        known.add(name)
    if not rows:
        raise ValueError("empty project")
    return {"crates": rows, "unsupported": errors, "driver_flags": ["--prove"]}


def snapshot(folder):
    """Hash relative names and contents, including modules, proofs and the manifest."""
    files = {}
    for item in sorted(folder.rglob("*")):
        name = item.relative_to(folder)
        if ".git" in name.parts:
            continue
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            raise ValueError(f"expected regular project files, found {name}")
        if item.is_file():
            with item.open("rb") as stream:
                files[str(name)] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def trial(manifest, driver, report):
    source = manifest.parent
    if not driver.is_absolute() or not driver.is_file():
        raise ValueError("supply the absolute path to the installed rattle-mac")
    if Path(tempfile.gettempdir()).resolve().is_relative_to(source):
        raise ValueError("set TMPDIR outside the project")
    report["before"] = snapshot(source)
    try:
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            copy = work / "project"
            shutil.copytree(source, copy, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            if snapshot(copy) != report["before"]:
                raise ValueError("project changed during copy")
            # The installed reader does not accept trailing comments.
            lines = [shlex.join([c["name"], c["root"], *c["dependencies"]])
                     for c in report["crates"]]
            project = copy / manifest.name
            project.write_text("\n".join(lines) + "\n", encoding="utf-8")
            output = work / "app"
            build = subprocess.run([driver, project, *report["driver_flags"], "-o", output],
                                   cwd=copy, stdout=sys.stderr)
            report["build_status"] = build.returncode
            if build.returncode:
                return build.returncode
            run = subprocess.run([output], cwd=copy, stdout=subprocess.PIPE)
            report["stdout"] = run.stdout.decode(errors="replace")
            report["run_status"] = run.returncode
            return run.returncode
    finally:
        report["after"] = snapshot(source)
        if report["after"] != report["before"]:
            raise ValueError("original project changed during trial")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--run", type=Path, metavar="ABSOLUTE_DRIVER",
                        help="build and execute trusted code in a temporary directory")
    args = parser.parse_args()
    report = {}
    status = 2
    try:
        manifest = args.project.parent.resolve() / args.project.name
        report = plan(manifest)
        if not report["unsupported"]:
            status = trial(manifest, args.run, report) if args.run else 0
    except (OSError, ValueError) as exc:
        report["error"] = str(exc)
    print(json.dumps(report, indent=2))
    return status


if __name__ == "__main__":
    sys.exit(main())
