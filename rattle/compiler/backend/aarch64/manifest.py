#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind a release compiler to the source files that proofs read.

An AArch64 build replaces some crates, so the manifest is taken from Bazel's
actions, after that selection. It has the bytes of the files that the compiler is
compiled from, and those that the given proof tests read. A crate counts as proved
if one of these proofs read every file that it is compiled from, byte for byte.
The compiler as a whole has no theorem.

    python3 compiler/backend/aarch64/manifest.py write MANIFEST TEST... [BAZEL_OPTION]...
    python3 compiler/backend/aarch64/manifest.py publish MANIFEST NEW_FOLDER

`write` builds the compiler and runs the tests first, from the workspace's root, and
stops if one fails. `publish` copies the compiler and the manifest, and refuses if
any recorded file is changed or missing.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

COMPILER = "//compiler/cli/rattle:rattle"
PROOF = ("contracts", "theorem")
BUILD = ("interface", "codegen-interface", "shims", "mir", "bodies", "object", "build")
# A file under this folder stands for one of x86-64's.
OURS = "compiler/backend/aarch64/"


def digest(path):
    found = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1 << 20), b""):
            found.update(part)
    return found.hexdigest()


def actions(query, is_wanted):
    """The label, words and input files of each action that those with `is_wanted` need, from
    aquery's JSON. It also lists actions that nothing asked for, and those did not run."""
    fragments = {f["id"]: f for f in query.get("pathFragments", [])}

    def path(number):
        parts = []
        while number:
            parts.append(fragments[number]["label"])
            number = fragments[number].get("parentId")
        return "/".join(reversed(parts))

    artifacts = {a["id"]: path(a["pathFragmentId"]) for a in query.get("artifacts", [])}
    sets = {s["id"]: s for s in query.get("depSetOfFiles", [])}
    labels = {t["id"]: t["label"] for t in query.get("targets", [])}
    every = query.get("actions", [])
    maker = {out: n for n, action in enumerate(every) for out in action.get("outputIds", [])}

    def inputs(action):
        files, seen, wanted = set(), set(), list(action.get("inputDepSetIds", []))
        while wanted:
            number = wanted.pop()
            if number not in seen:
                seen.add(number)
                files.update(sets[number].get("directArtifactIds", []))
                wanted.extend(sets[number].get("transitiveDepSetIds", []))
        return files

    todo = [n for n, a in enumerate(every) if is_wanted(labels[a["targetId"]], a["mnemonic"])]
    needed = set(todo)
    while todo:
        action = every[todo.pop()]
        files = inputs(action)
        fresh = {maker[f] for f in files if f in maker} - needed
        needed |= fresh
        todo.extend(fresh)
        if action["mnemonic"].startswith("Rattle") and "--crate-name" in action.get("arguments", []):
            yield labels[action["targetId"]], action["arguments"], sorted(artifacts[f] for f in files)


def listed(names, files):
    """One hash for many files, whose own hashes are in `files`."""
    lines = "".join(f"{files[name]}  {name}\n" for name in sorted(names))
    return {"files": len(names), "sha256": hashlib.sha256(lines.encode()).hexdigest()}


def manifest(built, tested, root, compiler):
    """The record for the actions of `built`, the compiler's, and of `tested`, the proof tests'."""
    files, crates, proofs, configuration = {}, {}, {}, set()

    def record(found, names):
        for file in names:
            if file not in files:
                files[file] = digest(root / file)
            found.add(file)

    for label, words, names in actions(built, lambda label, _: label == COMPILER):
        configuration.update(w for w in words[2:] if w.startswith("-O") or w in
                             ("--whole-program", "--baseline", "--no-fallback", "--sliced",
                              "--unproved"))
        if words[1] in BUILD:
            name = words[words.index("--crate-name") + 1]
            crate = crates.setdefault(label, {"name": name, "compiled": set()})
            record(crate["compiled"], [f for f in names if f.endswith(".rt")])
    for label, words, names in actions(tested, lambda _, mnemonic: mnemonic == "TestRunner"):
        if words[1] in PROOF:
            proof = proofs.setdefault(label, {"rt": set(), "antt": set(), "omitted": set()})
            record(proof["rt"], [f for f in names if f.endswith(".rt")])
            record(proof["antt"], [f for f in names if f.endswith(".antt")])
            proof["omitted"].update(b for a, b in zip(words, words[1:]) if a == "--unproved-module")
    if not proofs:
        raise ValueError("no proof step ran")

    unproved, partly = [], {}
    for label, crate in sorted(crates.items()):
        wanted = {files[f] for f in crate["compiled"]}
        crate["proved by"] = sorted(p for p, it in proofs.items()
                                    if wanted <= {files[f] for f in it["rt"]})
        if not crate["proved by"]:
            unproved.append(label)
            # A proof of this crate that read other bytes than those compiled proves another crate.
            close = [p for p, it in proofs.items() if crate["compiled"] & it["rt"] or p == label]
            if close:
                raise ValueError(f"{label} is compiled from bytes that no proof step read, "
                                 f"not even that of {close[0]}")
        elif all(proofs[p]["omitted"] for p in crate["proved by"]):
            partly[label] = sorted(set.intersection(
                *(proofs[p]["omitted"] for p in crate["proved by"])))
    replacements = sorted({f for c in crates.values() for f in c["compiled"] if OURS in f})
    if not replacements:
        raise ValueError("no AArch64 replacement was selected: is this an AArch64 build?")
    bound = {f for c in crates.values() if c["proved by"] for f in c["compiled"]}
    return {"compiler": {"sha256": digest(compiler), "flags": sorted(configuration)},
            "files": files,
            "crates": {label: {**c, "compiled": sorted(c["compiled"])} for label, c in crates.items()},
            "proofs": {label: {"rt": sorted(p["rt"]), "omitted": sorted(p["omitted"]),
                               "antt": listed(p["antt"], files)} for label, p in proofs.items()},
            "replacements": replacements,
            "exclusions": {"the compiler as a whole": "no theorem covers its code",
                           "crates that none of these proofs covers": unproved,
                           "replacements that none of these proofs covers":
                               [f for f in replacements if f not in bound],
                           "modules proved only as far as used": partly}}


def check(record, root, compiler):
    """Refuses unless every recorded file, and the compiler, still has its bytes."""
    recorded = record["files"]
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


def write(out, tests, options):
    if out.exists():
        raise ValueError(f"choose a new manifest file, found {out}")
    # A step's generated files are not on the disk if Bazel found its result in a cache.
    everything = [*options, r"--remote_download_regex=.*\.(antt|rt)$"]
    bazel("build", *everything, COMPILER)
    bazel("test", *everything, *tests)
    built, tested = (json.loads(bazel("aquery", *options, f"deps(set({' '.join(targets)}))",
                                      "--output=jsonproto", "--include_param_files"))
                     for targets in ([COMPILER], tests))
    root = Path(bazel("info", *options, "execution_root").strip())
    compiler = bazel("cquery", *options, COMPILER, "--output=files").split()[0]
    record = manifest(built, tested, root, root / compiler)
    record["compiler"]["options"] = list(options)
    record["compiler"]["bazel"] = bazel("--version").strip()
    record["compiler"]["tests"] = list(tests)
    record["root"], record["executable"] = str(root), compiler
    with out.open("x") as stream:
        json.dump(record, stream, indent=2, sort_keys=True)
        stream.write("\n")
    left = record["exclusions"]
    print(f"{len(record['crates'])} crates, "
          f"{len(left['crates that none of these proofs covers'])} not covered; "
          f"{len(record['replacements'])} replacement files, "
          f"{len(left['replacements that none of these proofs covers'])} not covered")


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
    tests = [word for word in argv[2:] if not word.startswith("-")]
    if tests and argv[0] == "write":
        write(Path(argv[1]).resolve(), tests, [word for word in argv[2:] if word.startswith("-")])
    elif len(argv) == 3 and argv[0] == "publish":
        publish(Path(argv[1]).resolve(), Path(argv[2]).resolve())
    else:
        raise ValueError(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, KeyError) as error:
        sys.exit(f"manifest: {error}")
