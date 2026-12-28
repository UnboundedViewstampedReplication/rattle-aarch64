#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind a release compiler to the source files that its proofs read.

An AArch64 build replaces some crates, so the manifest is taken from Bazel's
actions, after that selection: for each crate, the bytes of the files that its
proof steps and its compile steps are given.

    python3 compiler/backend/aarch64/manifest.py write MANIFEST [BAZEL_OPTION]...
    python3 compiler/backend/aarch64/manifest.py publish MANIFEST NEW_FOLDER

`write` builds the compiler and gets its verdict first, from the workspace's
root. `publish` copies the compiler and the manifest, and refuses if any recorded
file is changed or missing.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

COMPILER = "//compiler/cli/rattle:rattle"
VERDICT = "//compiler/cli/rattle:rattle_verdict_test"
PROOF = ("contracts", "theorem")
BUILD = ("interface", "codegen-interface", "shims", "mir", "bodies", "object", "build")
# A file under this folder stands for one of x86-64's.
OURS = "compiler/backend/aarch64/"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def actions(query):
    """Each action's words and the paths of its inputs, from aquery's JSON."""
    fragments = {f["id"]: f for f in query.get("pathFragments", [])}

    def path(number):
        parts = []
        while number:
            parts.append(fragments[number]["label"])
            number = fragments[number].get("parentId")
        return "/".join(reversed(parts))

    artifacts = {a["id"]: path(a["pathFragmentId"]) for a in query.get("artifacts", [])}
    sets = {s["id"]: s for s in query.get("depSetOfFiles", [])}
    for action in query.get("actions", []):
        files, seen, wanted = set(), set(), list(action.get("inputDepSetIds", []))
        while wanted:
            number = wanted.pop()
            if number not in seen:
                seen.add(number)
                files.update(artifacts[a] for a in sets[number].get("directArtifactIds", []))
                wanted.extend(sets[number].get("transitiveDepSetIds", []))
        yield action["mnemonic"], action.get("arguments", []), sorted(files)


def manifest(query, root, compiler):
    """The record for the actions of `query`, whose inputs are below `root`."""
    crates, configuration = {}, set()
    for mnemonic, words, files in actions(query):
        if not mnemonic.startswith("Rattle") or "--crate-name" not in words:
            continue
        step, name = words[1], words[words.index("--crate-name") + 1]
        kind = "proved" if step in PROOF else "compiled" if step in BUILD else None
        configuration.update(w for w in words[2:] if w.startswith("-O") or w in
                             ("--whole-program", "--baseline", "--no-fallback", "--sliced",
                              "--unproved"))
        if not kind:
            continue
        crate = crates.setdefault(name, {"proved": {}, "compiled": {}, "antt": {}, "omitted": []})
        for file in files:
            if file.endswith(".rt"):
                crate[kind][file] = digest(root / file)
            elif file.endswith(".antt") and kind == "proved":
                crate["antt"][file] = digest(root / file)
        crate["omitted"] = sorted(set(crate["omitted"]).union(
            words[i + 1] for i, w in enumerate(words[:-1]) if w == "--unproved-module"))
    if not any(c["proved"] for c in crates.values()):
        raise ValueError("no proof step reads a source file")
    unproved, partly = [], {}
    for name, crate in sorted(crates.items()):
        if not crate["proved"]:
            unproved.append(name)
            continue
        checked = set(crate["proved"].values())
        other = sorted(f for f, sha in crate["compiled"].items() if sha not in checked)
        if other:
            raise ValueError(f"crate {name} compiles bytes that no proof step read: {other[:5]}")
        if crate["omitted"]:
            partly[name] = crate["omitted"]
    replacements = sorted({f for c in crates.values() for f in c["compiled"] if OURS in f})
    if not replacements:
        raise ValueError("no AArch64 replacement was selected: is this an AArch64 build?")
    return {"compiler": {"sha256": digest(compiler), "flags": sorted(configuration)},
            "crates": crates, "replacements": replacements,
            "exclusions": {"crates without a proof step": unproved,
                           "modules proved only as far as used": partly}}


def check(record, root, compiler):
    """Refuses unless every recorded file, and the compiler, still has its bytes."""
    recorded = {}
    for crate in record["crates"].values():
        for kind in ("proved", "compiled", "antt"):
            recorded.update(crate[kind])
    missing = sorted(f for f in record["replacements"] if f not in recorded)
    if not record["replacements"] or missing:
        raise ValueError(f"the manifest lacks a replacement: {missing}")
    for file, sha in sorted(recorded.items()):
        if not (root / file).is_file():
            raise ValueError(f"missing: {file}")
        if digest(root / file) != sha:
            raise ValueError(f"changed: {file}")
    if digest(compiler) != record["compiler"]["sha256"]:
        raise ValueError("changed: the compiler's executable")


def bazel(*words):
    result = subprocess.run(["bazel", *words], stdout=subprocess.PIPE, text=True,
                            stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"bazel {words[0]} failed")
    return result.stdout


def write(out, options):
    if out.exists():
        raise ValueError(f"choose a new manifest file, found {out}")
    bazel("build", *options, COMPILER)
    bazel("test", *options, VERDICT)
    query = json.loads(bazel("aquery", *options, f"deps({COMPILER}) union deps({VERDICT})",
                             "--output=jsonproto", "--include_param_files"))
    root = Path(bazel("info", *options, "execution_root").strip())
    compiler = bazel("cquery", *options, COMPILER, "--output=files").split()[0]
    record = manifest(query, root, root / compiler)
    record["compiler"]["options"] = list(options)
    record["compiler"]["bazel"] = bazel("--version").strip()
    record["root"], record["executable"] = str(root), compiler
    with out.open("x") as stream:
        json.dump(record, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(f"{len(record['crates'])} crates, {len(record['replacements'])} replacement files")


def publish(file, out):
    record = json.loads(file.read_text())
    root = Path(record["root"])
    compiler = root / record["executable"]
    check(record, root, compiler)
    out.mkdir()
    shutil.copy(compiler, out / "rattle")
    shutil.copy(file, out / "manifest.json")
    if digest(out / "rattle") != record["compiler"]["sha256"]:
        shutil.rmtree(out)
        raise ValueError("changed: the compiler's executable, while it was copied")
    print(f"published {out}")


def main(argv):
    if len(argv) >= 2 and argv[0] == "write":
        write(Path(argv[1]).resolve(), argv[2:])
    elif len(argv) == 3 and argv[0] == "publish":
        publish(Path(argv[1]).resolve(), Path(argv[2]).resolve())
    else:
        raise ValueError(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, KeyError) as error:
        sys.exit(f"manifest: {error}")
