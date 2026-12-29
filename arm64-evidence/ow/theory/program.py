#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a tests/programs source target with the small backend and check its actual ELF."""
import argparse
from hashlib import sha256
import os
import shutil
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
MINI = ROOT / "rattle/bootstrap/aarch64/mini"


def check(log, kernel, digest):
    section = log.split(f"== final ({kernel} kernel): exit 0\n")
    if len(section) != 2:
        raise ValueError(f"no unique successful {kernel} run")
    s = section[1].split("== final (", 1)[0]
    for name in ("F0.final", "Program.theorem"):
        if not re.search(rf"^{re.escape(name)}: .*; axioms: none$", s, re.M):
            raise ValueError(f"missing axiom audit for {name}")
    for label in ("the statement's words:", "the file:"):
        if not re.search(rf"^{re.escape(label)} .*sha256 {digest}$", s, re.M):
            raise ValueError(f"{label} differs from ELF")
    for failure in ("piece", "main", "dropped"):
        if f"== {failure} ({kernel} kernel): exit 1" not in s or f"refused: {failure}\n" not in s:
            raise ValueError(f"missing refusal of {failure}")


def image_digest(directory):
    image = directory / "cat"
    summary = (directory / "summary.txt").read_text()
    stubs = re.findall(r"^stubs: *([0-9]+)$", summary, re.M)
    if len(stubs) != 1:
        raise ValueError("missing or ambiguous stub count")
    if int(stubs[0]):
        raise ValueError(f"{stubs[0]} overflow stubs, see {directory / 'summary.txt'}")
    data = image.read_bytes()
    digest = sha256(data).hexdigest()
    if (re.findall(r"^size: *([0-9]+)$", summary, re.M) != [str(len(data))]
            or re.findall(r"^([0-9a-f]{64})  .+$", summary, re.M) != [digest]):
        raise ValueError("generated size or digest differs from the ELF")
    return digest


def run(args):
    if not re.fullmatch(r"[a-zA-Z0-9_]+", args.program):
        raise ValueError("use a program name under rattle/tests/programs")
    target = ROOT / "rattle/tests/programs" / args.program
    if not (target / "BUILD.bazel").is_file():
        raise ValueError(f"no Bazel target directory at {target}")
    out = args.output.resolve()
    out.mkdir()
    if not (ROOT / "rattle/build/rattle").is_file():
        raise ValueError("missing rattle/build/rattle, follow ARM64.md to bootstrap first")
    if not shutil.which(os.environ.get("BAZEL", "bazel")):
        raise ValueError("missing Bazel executable, set BAZEL to the Linux binary")
    env = dict(os.environ, KERNEL=args.kernel)
    env.pop("ANTT_CACHE_DIR", None)
    for step, paths in (("run", ["generated"]), ("final", ["proof", "generated"])):
        log = out / (step + ".log")
        with log.open("xb") as stream:
            result = subprocess.run(["bash", MINI / (step + ".sh"),
                                     *(out / p for p in paths), args.program],
                                    cwd=ROOT / "rattle", env=env, stdout=stream, stderr=subprocess.STDOUT)
        if result.returncode:
            reason = "failed or exhausted resources"
            if result.returncode in (3, 137, -9) or re.search(
                    r"(?i)out of memory|step.limit reached|no space left|memory.limit exceeded|ResourceLimit",
                    log.read_text(errors="replace")):
                reason = "resource limit or killed"
            raise ValueError(f"{step} {reason} (exit {result.returncode}), inspect {log}")
        if step == "run":
            digest = image_digest(out / "generated")
    image = out / "generated/cat"
    if image_digest(out / "generated") != digest:
        raise ValueError("ELF changed during proof")
    check(log.read_text(errors="replace"), args.kernel, digest)
    os.link(image, out / args.program)
    print(f"PASS {args.kernel} {digest} {out / args.program}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("program")
    p.add_argument("output", type=Path, help="a fresh directory outside the checkout")
    p.add_argument("--kernel", choices=["new", "proved"], default="new")
    try:
        run(p.parse_args())
    except (OSError, ValueError) as err:
        sys.exit(f"STOP {err}. No certified output published. No fallback output.")
