#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Measure the cost of one proof by stage: the logic, the library and the program.

  python3 -B arm64-evidence/proof_cost.py run --compiler RATTLE --share SHARE --out NEW_DIR \\
      [--cache DIR] PROGRAM.rt|PROGRAM.crates
  python3 -B arm64-evidence/proof_cost.py compare REPORT.json REPORT.json

`run` gives the commands of the Mac package's proof driver (macos/package/dev/host/proof.py), one
at a time, on macOS or Linux. SHARE is the installed `share/rattle` folder, with `library`, `logic`
and `host`. NEW_DIR gets `report.json` and the compiler's output. Everything the commands write is
in its `work` folder, which is removed when the run ends, unless `--keep-work` is given.
`compare` prints two reports side by side, and refuses if their inputs differ.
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
import threading
import time
import types

MACOS = Path(__file__).resolve().parents[1] / "macos"
sys.path[:0] = [str(MACOS), str(MACOS / "package/dev/host")]
import cross
import proof

STAGES = ("logic", "library", "program")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree(label, root):
    return [(f"{label}/{path.relative_to(root).as_posix()}", sha256(path))
            for path in sorted(root.rglob("*")) if path.is_file()
            and "__pycache__" not in path.parts]


def crates_of(share, source):
    units = cross.project(source)
    need = {d for _, _, deps in units for d in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    crates = [(n, share / "library" / n / "src/lib.rt", deps)
              for n, deps in cross.LIBRARY.items() if n in need]
    return crates + [(n, source.parent / path, deps) for n, path, deps in units]


def input_files(share, source):
    """Every file the proof may read, by a name that is the same on both hosts."""
    files = tree("library", share / "library") + tree("logic", share / "logic")
    files.append(("host/Lib.antt", sha256(share / "host/Lib.antt")))
    folders = {source.parent}
    folders.update(path.parent.parent if path.parent.name == "src" else path.parent
                   for _, path, _ in crates_of(share, source) if not path.is_relative_to(share))
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix in (".rt", ".rs", ".antt", ".crates"):
                files.append((f"project/{path.relative_to(source.parent).as_posix()}", sha256(path)))
    return sorted(set(files))


def disk_bytes(folder):
    total = 0
    for root, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(root, name)).st_blocks * 512
            except FileNotFoundError:
                pass
    return total


class Meter:
    """Stands in for `subprocess` in the driver, and times each command that it runs."""

    def __init__(self, work, log):
        self.work, self.log, self.commands = work, log, []
        self.peak = 0
        self.done = threading.Event()
        self.sampler = threading.Thread(target=self.sample, daemon=True)
        self.sampler.start()

    def sample(self):
        while not self.done.wait(0.5):
            self.peak = max(self.peak, disk_bytes(self.work))

    def stop(self):
        self.done.set()
        self.sampler.join()

    def run(self, command, cwd, **_):
        words = [str(word) for word in command]
        action, crate = words[1], words[3]
        stage = "logic" if action == "logic" else "library" if crate in cross.LIBRARY else "program"
        self.peak = disk_bytes(self.work)
        before = time.monotonic()
        child = subprocess.Popen(words, cwd=cwd, stdin=subprocess.DEVNULL,
                                 stdout=self.log, stderr=self.log)
        _, status, usage = os.wait4(child.pid, 0)
        seconds = time.monotonic() - before
        child.returncode = os.waitstatus_to_exitcode(status)
        scratch = disk_bytes(self.work)
        # macOS counts the peak in bytes, Linux in KiB.
        peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        self.commands.append({
            "stage": stage, "action": action, "crate": crate, "seconds": round(seconds, 3),
            "peak_rss_bytes": peak, "threads": int(words[words.index("--threads") + 1]),
            "scratch_bytes": scratch, "scratch_peak_bytes": max(self.peak, scratch),
            "exit": child.returncode})
        print(f"{stage}: {action} {crate}: {seconds:.1f} s", file=sys.stderr, flush=True)
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, words)


def by_stage(commands):
    stages, scratch = {}, 0
    for stage in STAGES:
        own = [c for c in commands if c["stage"] == stage]
        if own:
            stages[stage] = {
                "commands": len(own), "seconds": round(sum(c["seconds"] for c in own), 1),
                "peak_rss_bytes": max(c["peak_rss_bytes"] for c in own),
                "scratch_added_bytes": own[-1]["scratch_bytes"] - scratch,
                "scratch_peak_bytes": max(c["scratch_peak_bytes"] for c in own),
                "threads": sorted({c["threads"] for c in own})}
            scratch = own[-1]["scratch_bytes"]
    return stages


def host():
    mac = sys.platform == "darwin"
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return {"system": "macOS " + platform.mac_ver()[0] if mac else "Linux " + platform.release(),
            "machine": platform.machine(), "processors": os.cpu_count(), "memory_bytes": memory}


def run(args):
    share, source = args.share.resolve(strict=True), args.program.resolve(strict=True)
    compiler = args.compiler.resolve(strict=True)
    out = args.out.resolve()
    work = out / "work"
    (work / "tmp").mkdir(parents=True)
    os.environ["TMPDIR"] = str(work / "tmp")
    cache = args.cache.resolve() if args.cache else None
    files = input_files(share, source)
    state = "off: every step runs"
    if cache:
        kept = sum(path.is_file() for path in cache.rglob("*")) if cache.is_dir() else 0
        state = f"{'filled' if kept else 'empty'}: {kept} files in it before the run"
    report = {"host": host(), "compiler_sha256": sha256(compiler), "source": args.source,
              "inputs_sha256": hashlib.sha256(json.dumps(files).encode()).hexdigest(),
              "input_files": len(files), "proof_cache": state,
              "load_before": round(os.getloadavg()[0], 1)}
    with open(out / "compiler.log", "wb") as log:
        meter = Meter(work, log)
        proof.subprocess = types.SimpleNamespace(
            run=meter.run, DEVNULL=subprocess.DEVNULL,
            CalledProcessError=subprocess.CalledProcessError)
        started = time.monotonic()
        try:
            mir = proof.verify(compiler, share, crates_of(share, source), work, cache=cache)
            report.update(passed=True, mir_sha256=hashlib.sha256(mir).hexdigest())
        except subprocess.CalledProcessError as error:
            report.update(passed=False, failed=f"{error.cmd[1]} {error.cmd[3]}")
        finally:
            meter.stop()
            unchanged = files == input_files(share, source)
            if not args.keep_work:
                shutil.rmtree(work)
    report.update(seconds=round(time.monotonic() - started, 1),
                  load_after=round(os.getloadavg()[0], 1),
                  inputs_unchanged=unchanged,
                  stages=by_stage(meter.commands), commands=meter.commands)
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    return 0 if report["passed"] and report["inputs_unchanged"] else 1


def compare(args):
    first, second = (json.loads(path.read_text()) for path in args.reports)
    for report in (first, second):
        if not (report["passed"] and report["inputs_unchanged"]):
            sys.exit("refused: a report of a run that did not pass on unchanged inputs")
    if first["inputs_sha256"] != second["inputs_sha256"]:
        sys.exit("refused: the two runs read different inputs")

    def steps(report):
        return [(c["action"], c["crate"]) for c in report["commands"]]

    print("| | " + " | ".join(f"{r['host']['system']}" for r in (first, second)) + " |")
    print("|---|---|---|")
    rows = [("processors, memory", lambda r: f"{r['host']['processors']}, "
             f"{r['host']['memory_bytes'] / 2**30:.0f} GiB"),
            ("proof cache", lambda r: r["proof_cache"].split(":")[0]),
            ("load before, after", lambda r: f"{r['load_before']}, {r['load_after']}")]
    for stage in STAGES:
        for label, key, unit, form in (
                ("commands", "commands", 1, "{:.0f}"), ("wall time, s", "seconds", 1, "{:.0f}"),
                ("peak memory, GiB", "peak_rss_bytes", 2**30, "{:.2f}"),
                ("scratch added, GiB", "scratch_added_bytes", 2**30, "{:.2f}"),
                ("threads", "threads", None, "{}")):
            rows.append((f"{stage}: {label}", lambda r, s=stage, k=key, u=unit, f=form:
                         "-" if s not in r["stages"] else
                         f.format(r["stages"][s][k] / u if u else
                                  ", ".join(map(str, r["stages"][s][k])))))
    rows.append(("whole run, s", lambda r: f"{r['seconds']:.0f}"))
    for label, value in rows:
        print(f"| {label} | {value(first)} | {value(second)} |")
    commands = "the same" if steps(first) == steps(second) else "different"
    same = first["mir_sha256"] == second["mir_sha256"]
    print(f"\ninputs {first['inputs_sha256'][:16]} ({first['input_files']} files); "
          f"commands: {commands}; same MIR: {'yes' if same else 'NO'}")
    return 0 if same else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    measure = commands.add_parser("run")
    measure.add_argument("--compiler", type=Path, required=True)
    measure.add_argument("--share", type=Path, required=True)
    measure.add_argument("--out", type=Path, required=True)
    measure.add_argument("--cache", type=Path, help="keep and reuse crate proofs here")
    measure.add_argument("--source", default="unstated", help="the compiler's revision, to record")
    measure.add_argument("--keep-work", action="store_true", help="keep what the commands wrote")
    measure.add_argument("program", type=Path)
    measure.set_defaults(action=run)
    both = commands.add_parser("compare")
    both.add_argument("reports", type=Path, nargs=2)
    both.set_defaults(action=compare)
    args = parser.parse_args()
    sys.exit(args.action(args))


if __name__ == "__main__":
    main()
