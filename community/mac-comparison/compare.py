#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and run two independent copies of one trusted Mac project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from freeze import HERE, verify
from import_project import plan, snapshot


def proof(port, explicit, code, log):
    if explicit and re.search(
            r"(?:unsupported|unknown|invalid|unrecognized|unexpected) (?:argument[s]?|flag|option)[^\n]*--prove"
            r"|--prove (?:is )?(?:unsupported|not supported)", log, re.I):
        return "unsupported"
    if code:
        if "theorem failed" in log or (explicit and port == "mpe" and (
                code == 5 or "rattle-prove: error:" in log)):
            return "proof step failed"
        return "unknown"
    if "Program MIR checked." in log:
        return "MIR checked"
    if port == "mpe" and explicit and re.search(r"rattle-mac: phase prove .*rattle-prove exit 0[;) ]", log):
        return "MIR checked (driver)"
    if port == "mpe" and not explicit and "rattle-mac: route: plain" in log:
        return "none (documented default)"
    return "unconfirmed"


def invoke(cmd, folder, env):
    proc = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, stdin=subprocess.DEVNULL)
    return dict(exit=proc.returncode, stdout=proc.stdout.decode(errors="backslashreplace"),
                stderr=proc.stderr.decode(errors="backslashreplace"),
                stdout_sha256=hashlib.sha256(proc.stdout).hexdigest(),
                stderr_sha256=hashlib.sha256(proc.stderr).hexdigest())


def trial(port, driver, manifest, sha, explicit):
    row = dict(driver=str(driver), status="build failed", generator="unknown",
               proof="unknown", build_seconds=None, build=None, run=None)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "project"
        shutil.copytree(manifest.parent, copy, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        if snapshot(copy) != sha:
            raise ValueError("input changed while copying")
        binary = Path(tmp) / "output"
        flags = ["--prove"] if explicit else []
        env = dict(os.environ, PATH=str(driver.parent) + os.pathsep + os.environ["PATH"])
        try:
            start = time.monotonic()
            build = row["build"] = invoke([driver, manifest.name, *flags, "-o", binary], copy, env)
            elapsed = time.monotonic() - start
            log = build["stdout"] + "\n" + build["stderr"]
            row["proof"] = proof(port, explicit, build["exit"], log)
            if row["proof"] == "unsupported":
                row["status"] = "unsupported"
            elif not build["exit"]:
                row["status"] = "run failed"
                row["generator"] = "baseline (documented)"
                run = row["run"] = invoke([binary], copy, env)
                row["build_seconds"] = round(elapsed, 4)
                row["status"] = "ran" if run["exit"] == 0 else "nonzero exit"
        except OSError as exc:
            row["error"] = str(exc)
    return row


def compare(manifest, ours, mpe, explicit):
    if not all(d.is_absolute() and d.is_file() and os.access(d, os.X_OK) for d in (ours, mpe)):
        raise ValueError("provide absolute paths to both installed executables")
    if ours.samefile(mpe):
        raise ValueError("both paths select the same driver")
    if Path(tempfile.gettempdir()).resolve().is_relative_to(manifest.parent):
        raise ValueError("set TMPDIR outside the project")
    unsupported = plan(manifest)["unsupported"]
    if unsupported:
        raise ValueError(unsupported[0])
    sha = snapshot(manifest.parent)
    rows = {port: trial(port, driver, manifest, sha, explicit)
            for port, driver in (("ours", ours), ("mpe", mpe))}
    if snapshot(manifest.parent) != sha:
        raise ValueError("original project changed during comparison")
    runs = [r["run"] for r in rows.values()]
    same = None
    if all(runs):
        same = all(runs[0][field] == runs[1][field]
                   for field in ("exit", "stdout_sha256", "stderr_sha256"))
    return dict(project=manifest.name, input_sha256=sha, mode="--prove" if explicit else "default",
                results=rows, same_outputs_and_exit=same)


def display(report):
    print(report["project"], report["mode"], report["input_sha256"])
    def line(title, left, right):
        print(f"{title:16} {str(left):32} {right}")
    line("", "Rattle ARM64", "Rattle MPE")
    rows = list(report["results"].values())
    for key in ("status", "build_seconds", "generator", "proof"):
        line(key, *(r[key] if r[key] is not None else "n/a" for r in rows))
    for phase in ("build", "run"):
        line(phase + " exit", *(r[phase]["exit"] if r[phase] else "n/a" for r in rows))
    for key in ("stdout", "stderr"):
        line(key, *(ascii(r["run"][key]) if r["run"] else "n/a" for r in rows))
    print("Outputs and exit match:", {True: "yes", False: "no", None: "incomplete"}[
        report["same_outputs_and_exit"]])
    for name, row in report["results"].items():
        if "error" in row:
            print(name, ascii(row["error"]))
        if row["build"] and row["build"]["exit"]:
            print(name, ascii((row["build"]["stderr"] or row["build"]["stdout"])[-500:]))
    print("Proof labels concern MIR only. No Mac executable theorem is inferred.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ours", type=Path, required=True)
    parser.add_argument("--mpe", type=Path, required=True)
    parser.add_argument("project", type=Path, nargs="?")
    parser.add_argument("--prove", action="store_true", help="request proof on both builds")
    parser.add_argument("--json", action="store_true", help="include both complete build logs")
    args = parser.parse_args()
    try:
        if args.project is None:
            verify(HERE)
            args.project = HERE / "fixtures/app.crates"
        manifest = args.project.parent.resolve() / args.project.name
        report = compare(manifest, args.ours, args.mpe, args.prove)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        display(report)
    success = all(r["status"] == "ran" and (not args.prove or r["proof"].startswith("MIR checked"))
                  for r in report["results"].values())
    return 0 if success and report["same_outputs_and_exit"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
