#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check changed library sources with the compiler and checker of an accepted earlier run.

  python3 -B macos/package/dev/host/pinned.py pin KEY > pin.json
  python3 -B macos/package/dev/host/pinned.py check pin.json --kit RUN/kit OUT

KEY and RUN/kit are those of a run of isolated.py. A pinned check says that the earlier compiler
accepts the library sources of this checkout. It says nothing about the compiler of this checkout,
and it is not a run of isolated.py: its record can't be reused or pinned.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated
from isolated import identity, require, sha

MODE = "pinned-toolchain"
LABEL = ("checked by a pinned toolchain: not accepted by the current compiler, "
         "and not a full run")
PINNED = ("run", "commit", "compiler", "checker")
STORE = Path.home() / "Library/Caches/rattle/isolated"


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


def accepted(store, key):
    """The record of the run that the pin names, whole and from a committed revision."""
    record = isolated.stored(store / f"{key}.json")
    require(record, f"invalid origin: no whole record of a run for {key[:16]}")
    require(all(name in record for name in (*PINNED, "graph", "parts")),
            "invalid origin: the record names no toolchain")
    require(record.get("modified") is False, "invalid origin: the run was of uncommitted sources")
    return record


def pin(store, key):
    record = accepted(store, key)
    return {"mode": MODE, "key": key, "logic": record["parts"]["logic"],
            "record": identity(record), **{name: record[name] for name in PINNED}}


def origin(repo, store, pinned, kit):
    require(pinned.get("mode") == MODE, "invalid origin: not a pin")
    record = accepted(store, pinned["key"])
    require(identity(record) == pinned.get("record") and pin(store, pinned["key"]) == pinned,
            "invalid origin: the pin differs from the run's record")
    try:
        git(repo, "merge-base", "--is-ancestor", record["commit"], "HEAD")
    except subprocess.CalledProcessError:
        raise ValueError("invalid origin: the run's commit is not in this history") from None
    for name, binary in (("compiler", "rattle-host"), ("checker", "antt-core")):
        path = kit / "bin" / binary
        require(path.is_file() and sha(path) == record[name],
                f"invalid origin: {binary} is not the run's {name}")
    return record


def sources(repo):
    """The digests of the logic and the graph of the libraries of this checkout."""
    logic = []
    for name in isolated.tracked(repo):
        if isolated.group(name) == "logic":
            path = repo / name
            logic.append((name, "link " + os.readlink(path) if path.is_symlink() else sha(path)))
    return identity(sorted(logic)), isolated.origin(repo)["graph"]


def differences(repo, commit):
    """The compiler's and the checker's sources that the pinned binaries were not built from."""
    return git(repo, "diff", "--name-status", "--no-renames", commit, "--", "antt",
               "rattle/compiler").splitlines()


def stage_library(repo, kit, record, into):
    """The pinned binaries, logic and scripts, with the library sources of the checkout."""
    share = into / "share/rattle"
    for name in isolated.tracked(repo):
        if name == "macos/cross.py" or name.startswith("macos/package/dev/host/"):
            isolated.copy(repo / name, into.parent / "repo" / name)
    for folder in ("bin", "share/rattle/logic", "share/rattle/host"):
        shutil.copytree(kit / folder, into / folder, symlinks=True)
    digests = {}
    for name in isolated.tracked(repo):
        if name.startswith("rattle/library/"):
            # The proof driver takes files only, so a link in the checkout is read here.
            source = (repo / name).resolve(strict=True)
            require(source.is_relative_to(repo), f"input leaves the checkout at {name}")
            if source.is_file():
                digests[name] = isolated.copy(source, share / name.removeprefix("rattle/"))
    return identity(sorted(digests.items()))


def check(repo, store, pinned, kit, out):
    require(not os.path.lexists(out), "choose a new output directory")
    record = origin(repo, store, pinned, kit)
    logic, graph = sources(repo)
    require(logic == record["parts"]["logic"],
            "changed logic: it is not the logic that the pinned run checked")
    require(graph == record["graph"],
            "incompatible bootstrap: the library crates or their dependencies differ")
    changed = differences(repo, record["commit"])
    out.mkdir(parents=True)
    out = out.resolve()
    library = stage_library(repo, kit, record, out / "kit")
    for name in ("bin/rattle-host", "bin/antt-core"):
        require(sha(out / "kit" / name) == sha(kit / name), "a binary changed while copied")
    print(f"PINNED CHECK with the toolchain of run {record['run']}, commit {record['commit'][:12]}")
    print(f"{len(changed)} compiler and checker source files differ from the pinned binaries':")
    for line in changed:
        print("  " + line)
    sys.stdout.flush()
    isolated.confined(out, isolated.linker(),
                      [sys.executable, "-B", "-s", "-c", isolated.PROVE, out / "repo", out / "kit",
                       out / "proof"], check=True)
    result = {"mode": MODE, "label": LABEL, "pinned": pinned,
              "checked_commit": git(repo, "rev-parse", "HEAD").strip(), "library": library,
              "differences": changed}
    (out / "pinned-check.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"PINNED CHECK passed: {LABEL}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repository", type=Path, default=isolated.REPO)
    parser.add_argument("--store", type=Path, default=STORE)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("pin", help="write the pin of a stored run").add_argument("key")
    run = actions.add_parser("check", help="check this checkout's libraries with a pinned toolchain")
    run.add_argument("pin", type=Path)
    run.add_argument("--kit", type=Path, required=True)
    run.add_argument("out", type=Path)
    args = parser.parse_args()
    try:
        repo, store = args.repository.resolve(strict=True), args.store.absolute()
        if args.action == "pin":
            print(json.dumps(pin(store, args.key), indent=2))
        else:
            check(repo, store, json.loads(args.pin.read_bytes()), args.kit.resolve(strict=True),
                  args.out)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"pinned: a step failed with status {error.returncode}\n")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"pinned: {error}\n")


if __name__ == "__main__":
    main()
