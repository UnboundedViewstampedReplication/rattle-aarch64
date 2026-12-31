#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Record the native server test processes, preserving both output streams verbatim."""
import argparse
from base64 import b64decode, b64encode
from collections import Counter
import json
import os
from pathlib import Path
import platform
import re
import resource
import signal
import subprocess
import tempfile

MACHINES = {"x86_64-linux": 62, "aarch64-linux": 183}
PASSED, MISSING = 50, 52  # rattle/bazel/harness/protocol.rt
WIDE_ID = "f385d552b8f687a7"
WIDE_NAME = ("server::tests::asynch::two_thousand_idle_connections_and_active_requests"
             "_are_served_by_a_fixed_number_of_threads")


def inventory(out):
    rows = json.loads((out / "inventory.json").read_text())
    exports = json.loads((out / "exported.json").read_text())
    if (Counter(r["kind"] for r in rows) != {"ordinary": 150, "abort": 6, "unwind": 1}
            or len({r["name"] for r in rows}) != 157 or len({r["id"] for r in rows}) != 157
            or any(not r["name"].startswith("server::") or not re.fullmatch("[0-9a-f]{16}", r["id"])
                   for r in rows)):
        raise ValueError("invalid or incomplete server inventory")
    expected = sorted(r["id"] for r in rows if r["kind"] != "unwind")
    if exports != expected:
        raise ValueError(f"server export mismatch: expected 156 unique sorted IDs, got {len(exports)}, "
                         f"missing {set(expected) - set(exports)}, extra {set(exports) - set(expected)}")
    return rows


def check_binary(path, target):
    with path.open("rb") as f:
        header = f.read(64)
    if (len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01"
            or int.from_bytes(header[16:18], "little") not in (2, 3)
            or int.from_bytes(header[18:20], "little") != MACHINES[target]):
        raise ValueError(f"{path} is not a {target} executable")
    path.chmod(0o755)  # GitHub's artifact download loses execute permissions.


def capture(command, seconds=60):
    with tempfile.TemporaryDirectory() as work:
        with subprocess.Popen(command, cwd=work, env={"PATH": "/usr/bin:/bin", "TMPDIR": work, "STACK_SERVER_WIDE": "1"},
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              start_new_session=True) as proc:
            try:
                stdout, stderr = proc.communicate(timeout=seconds)
                return proc.returncode, stdout, stderr
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                stdout, stderr = proc.communicate()
                return None, stdout, stderr


def record(out, case, *, reference=False):
    rust = reference or case["kind"] == "unwind"
    if rust:
        command = [out / "server-rust", "--exact", case["name"].removeprefix("server::"),
                   "--format", "terse", "--test-threads=1"]
    else:
        command = [out / "server-tests", case["id"]]
    status, stdout, stderr = capture(command)
    # A rustc filter matching nothing also returns zero. Require a real selected test.
    missing = (not re.search(rb"(?m)^running 1 test\s*$", stdout) if rust else status == MISSING)
    return dict(case, engine="rustc" if rust else "rattle", status=status,
                signal=-status if status is not None and status < 0 else None,
                timeout=status is None, missing=missing, ok=not missing and status == (0 if rust else PASSED),
                stdout=b64encode(stdout).decode("ascii"), stderr=b64encode(stderr).decode("ascii"))


def check_workers(row):
    # The test skips its name assertion when /proc cannot be read.
    output = b64decode(row["stdout"])
    print(output.decode(errors="replace"), end="")
    print(b64decode(row["stderr"]).decode(errors="replace"), end="")
    if (row["engine"] != "rattle" or row["status"] != PASSED
            or b"2000 connections served and kept open in " not in output
            or b"threads named wide-*: 6" not in output.splitlines()
            or b"800 requests on new connections beside 2000 idle ones:" not in output):
        raise SystemExit("missing six named threads or an incomplete server run")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=MACHINES)
    parser.add_argument("out", type=Path)
    parser.add_argument("--named-workers", action="store_true",
                        help="run only the experiment with Linux thread names")
    args = parser.parse_args()
    out = args.out.resolve(strict=True)
    if platform.system() != "Linux" or platform.machine() != args.target.split("-")[0]:
        parser.error(f"need a native {args.target} runner")
    cases = inventory(out)
    if args.named_workers:
        cases = [case for case in cases if case["id"] == WIDE_ID and case["name"] == WIDE_NAME]
        if len(cases) != 1 or cases[0]["kind"] != "ordinary":
            raise ValueError("missing the pinned 2000 connection test")
    for name in ("server-tests", "server-rust"):
        check_binary(out / name, args.target)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # wide() would relaunch the Rattle harness with rustc's --exact.
    # We already run just one test per fresh process. Match its file limit.
    _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    soft = 20000 if hard == resource.RLIM_INFINITY else min(20000, hard)
    if soft < 10000:
        raise RuntimeError(f"file limit too low for the wide server tests: {soft}")
    resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    print("file limit", soft)
    results = []
    for case in cases:
        row = record(out, case)
        results.append(row)
        print(args.target, row["engine"], row["name"], row["status"], flush=True)
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    # Check every unsuccessful Rattle case in the original Rust sources.
    # Keep these controls separate. They never change the Rattle verdicts.
    controls = [record(out, case, reference=True) for case, row in zip(cases, results)
                if row["engine"] == "rattle" and not row["ok"]]
    (out / "controls.json").write_text(json.dumps(controls, indent=2) + "\n")
    print("Rust controls passed", sum(row["ok"] for row in controls), "of", len(controls))
    missing = [row["name"] for row in results + controls if row["missing"]]
    if missing:
        raise SystemExit(f"tests not selected: {missing}")
    if args.named_workers:
        check_workers(results[0])


if __name__ == "__main__":
    main()
