#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the release's conditional ARM64 cat theorem locally, optionally link its Linux payload for macOS."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import handoff
from install import ROOT, digest, native, rejected

HERE = Path(__file__).resolve().parent
FLAGS = ["--kernel", "new", "-j", "4", "--step-limit", "400000000000",
         "--memory-limit", "32GiB", "--allow-native-ext", "nat,char,string",
         "--allow-axioms", "Prim.Axiom.lem,Prim.Axiom.ac",
         "--show", "Program.theorem", "--show", "Instance.theorem"]


def declaration(lines, name):
    marker = re.compile(r'^(?:sealed )?"' + re.escape(name) + r'" [:{]')
    positions = [i for i, line in enumerate(lines) if marker.match(line)]
    if len(positions) != 1:
        raise ValueError(f"expected exactly one declaration for {name}")
    return positions[0]


def claim(line):
    crates = re.findall(r'"Quoted-[^"]*\.code"', line)
    trimmed = re.sub(r'max_type_depth = \(?\\nat [0-9]+\)?', '', line, count=1)
    main = re.findall(r'\\nat ([0-9]+)', trimmed)
    if not crates or len(main) != 1:
        raise ValueError("ambiguous crate list or main id")
    return crates, main[0]


def control(source):
    lines = source.splitlines(keepends=True)
    i = declaration(lines, "Instance.theorem")
    expected = claim(lines[i])
    entry = r"\nat " + expected[1]
    if lines[i].count(entry) != 1:
        raise ValueError("ambiguous negative control")
    lines[i] = lines[i].replace(entry, r"\nat " + str(int(expected[1]) + 1))
    return expected, "".join(lines)


def accepted(status, text, expected):
    lines = text.splitlines()
    counts = re.findall(r"^checked: ([1-9][0-9]*) items?$", text, re.M)
    if status != 0 or len(counts) != 1 or lines[-1] != "passed":
        raise ValueError(f"checker did not pass, status {status}\n{text[-500:]}")
    for name in ("Program.theorem", "Instance.theorem"):
        i = declaration(lines, name)
        if i + 1 >= len(lines) or not re.fullmatch(r"-- it rests on .*; axioms: none", lines[i + 1]):
            raise ValueError(f"{name} must report no axioms")
        if claim(lines[i]) != expected:
            raise ValueError(f"{name} does not match the pinned crates and main")
    return int(counts[0])


def invoke(checker, caches, work, source):
    file = work / "instance.core.antt"
    file.write_text(source)
    result = subprocess.run([checker, *FLAGS, *caches, file], cwd=work, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, timeout=6 * 3600)
    return [result.returncode, result.stdout]


def key(checker, manifest_sha):
    policy = [digest(HERE / f) for f in ("install.py", "replay.py", "handoff.py")]
    data = [policy, digest(checker), manifest_sha, FLAGS]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def read_receipt(path, identity):
    data = json.loads(path.read_bytes())
    raw = json.dumps(data["runs"]).encode()
    if data["identity"] != identity or data["sha256"] != hashlib.sha256(raw).hexdigest():
        raise ValueError("invalid private receipt")
    return data["runs"]


def save_receipt(path, identity, runs):
    data = dict(identity=identity, runs=runs,
                sha256=hashlib.sha256(json.dumps(runs).encode()).hexdigest())
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "new"
        staged.write_text(json.dumps(data) + "\n")
        staged.chmod(0o600)
        os.replace(staged, path)


def replay(root, bundle, expected, checker, private_cache=None):
    native(checker)
    caches = handoff.verify(bundle, root, expected)
    identity = key(checker, expected)
    source = (root / handoff.INSTANCE).read_text()
    asked, wrong = control(source)
    path = None
    if private_cache:
        private_cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        if private_cache.stat().st_mode & 0o077 or private_cache.stat().st_uid != os.getuid():
            raise ValueError("use a private cache owned by you and mode 0700")
        path = private_cache / (identity + ".json")
    cached = path is not None and path.exists()
    if cached:
        positive, negative = read_receipt(path, identity)
        n = accepted(*positive, asked)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            positive = invoke(checker, caches, Path(tmp), source)
            n = accepted(*positive, asked)
            negative = invoke(checker, caches, Path(tmp), wrong)
    rejected(*negative, "Instance.theorem")
    if key(checker, expected) != identity or handoff.verify(bundle, root, expected) != caches:
        raise ValueError("inputs changed during replay")
    if path and not cached:
        save_receipt(path, identity, [positive, negative])
    return {"scope": "conditional ARM64 Linux cat theorem", "kernel": "new",
            "evidence": "reused private receipt" if cached else "fresh native check",
            "checked_items": n, "crates": len(asked[0]), "main": asked[1],
            "axioms": "none at both roots", "wrong_main": "rejected",
            "receipt_key": identity, "handoff_sha256": expected}


def translator_sources(root, work):
    shutil.copyfile(root / handoff.A64 / "macos/tool.rt", work / "tool.rt")
    source = (root / "rattle/compiler/cli/src/macos.rt").read_bytes()
    # Only the compiler CLI's in-place file writer depends on crate::disk.
    assembly, separator, _ = source.partition(b"/// Replaces the AArch64 Linux executable")
    if not separator or b"pub fn assembly(" not in assembly or b"crate::disk" in assembly:
        raise ValueError("unsupported macOS translator revision")
    (work / "macos.rt").write_bytes(assembly)


def link(root, bundle, expected, prefix, output):
    if output.is_symlink() or output.exists():
        raise ValueError("choose a new output file")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        tool, image, program = work / "translate", work / "image.s", work / "cat"
        translator_sources(root, work)
        subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py",
                        prefix, work / "tool.rt", "-o", tool], check=True)
        with (bundle / "cat.elf").open("rb") as elf, image.open("wb") as out:
            subprocess.run([tool], stdin=elf, stdout=out, check=True, timeout=120)
        subprocess.run([sys.executable, "-B", HERE.parent / "cross.py", image, "-o", program],
                       check=True, timeout=120)
        sample = bytes(range(256)) * 256
        process = subprocess.run([program], input=sample, stdout=subprocess.PIPE,
                                 check=True, timeout=30)
        if process.stdout != sample:
            raise ValueError("native cat failed the binary copy check")
        handoff.verify(bundle, root, expected)
        os.link(program, output)
    return {"mach_o_sha256": digest(output), "binary_copy": "passed", "mach_o_proved": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--expect", required=True, help="trusted SHA256 from handoff.py")
    parser.add_argument("--checker", type=Path, required=True, help="trusted native antt-core")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--cache", type=Path, help="opt in to reuse of local check receipts")
    parser.add_argument("--prefix", type=Path, help="native bootstrap prefix for linking")
    parser.add_argument("-o", "--output", type=Path, help="new Mach-O file, requires --prefix")
    args = parser.parse_args()
    if bool(args.output) != bool(args.prefix):
        parser.error("--prefix and --output go together")
    try:
        root, bundle = args.root.resolve(), args.bundle.resolve()
        answer = replay(root, bundle, args.expect, args.checker.resolve(), args.cache)
        if args.output:
            answer.update(link(root, bundle, args.expect, args.prefix.resolve(),
                               args.output.absolute()))
        print(json.dumps(answer, sort_keys=True))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"replay: {error}")


if __name__ == "__main__":
    main()
