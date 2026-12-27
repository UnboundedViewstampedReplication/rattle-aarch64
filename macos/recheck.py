#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay recorded Mac checks without treating missing jobs as successful."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

import status

ROOT = Path(__file__).resolve().parents[1]
GATE = "rattle/compiler/backend/aarch64/macos"


def checks(offline):
    ids = "D10 N08 N09 N10 N12 N13 N14"
    yield ids if offline else ids+" N11", f"{GATE}/test-runtime.py" + (" --offline" if offline else "")
    yield "D05", "macos/test_doctor.py"
    yield "N05 N06 N15", "macos/test_macho.py"
    yield "P13", "macos/test_validate.py"
    yield "O01", "macos/test_compare.py"
    yield "L01 L02 L03 L04 L05 L06 L07 L10 L11 L13 L15 L18 L20", "macos/live/test_step.py"
    yield "L14", "macos/live/test_mcp.py"
    yield "L09 L12 L16", "macos/trace/test_trace.py"
    yield "I10 I13", ("macos/python/test_python.py SignatureTests.test_offline_pip_source_installation "
                      "FixtureTests.test_crash_timeout_panic_and_recovery")
    yield "I01 I02 I03 I05", "macos/ffi/llvm/test_llvm_ffi.py"
    yield "I11 I12 I14", "macos/python/test_llvm_bridge.py"
    yield "I04 I06 I07 I08 I09", "macos/ffi/test.py"


def contracts():
    yield "N02 P06 L17", ("macos/contracts/test_contracts.py Native.test_real_kernel "
                         "Native.test_counterexample Native.test_real_receipts Native.test_live_and_stopped")
    yield "P08", "macos/contracts/test_build_llvm.py Native.test_publication"
    yield "O04", "macos/tutorial/test_relay.py"


def run(offline, checker=None, contracts_only=False, preview=None):
    rows = {r["id"]: r for r in status.read("evidence.tsv")}
    ids = {r["id"] for r in status.read("coverage.tsv")}
    passed, failed, runs = set(), set(), []
    env = os.environ.copy()
    selected = [] if contracts_only else list(checks(offline))
    if checker:
        env["RATTLE_CORE"] = str(checker.absolute())
        selected.extend(contracts())
    if preview:
        env["RATTLE_PREVIEW"] = str(preview.resolve(strict=True))
        selected.append(("D02 D03 D04 D07 D08 N01 P01 P02 P03 P04 P05 P07 P09",
                         "macos/checks/preview.py"))
    for group, script in selected:
        keys = set(group.split())
        if not keys.issubset(rows) or keys.intersection(passed | failed):
            raise ValueError(f"review ledger mapping for {group}")
        command = [sys.executable, "-B", *script.split()]
        print(f"Running {group} with {script}", flush=True)
        started = time.monotonic()
        try:
            limit = 1800 if script == "macos/checks/preview.py" else 360
            proc = subprocess.run(command, cwd=ROOT, env=env, timeout=limit,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            output, code = proc.stdout, proc.returncode
        except subprocess.TimeoutExpired as exc:
            output, code = exc.stdout or b"", 124
        skipped = bool(re.search(rb"skipped=[1-9]", output))
        if script.startswith(GATE):
            # The offline option deliberately excludes N11 from the selection.
            skipped |= any(f"PASS {key}".encode() not in output
                           for key in keys if key != "N14") or b"PASS N09 N14" not in output
        elif script == "macos/ffi/test.py":
            skipped |= (output.count(b"PASS Rust callback panic containment") != 2 or
                        b"PASS static ABI" not in output or b"PASS dlopen ABI" not in output)
        else:
            skipped |= not re.search(rb"Ran [1-9]\d* tests? in ", output) or b"\nOK\n" not in output
        if script == "macos/checks/preview.py":
            skipped |= any(f"PASS {key} ".encode() not in output for key in keys)
        ok = code == 0 and not skipped
        (passed if ok else failed).update(keys)
        print(output.decode(errors="replace").strip(), flush=True)
        runs.append({"ids": sorted(keys), "script": script, "passed": ok, "exit": code,
                     "output_sha256": hashlib.sha256(output).hexdigest(),
                     "elapsed_seconds": round(time.monotonic()-started, 3)})
    return {"total": len(ids), "machine": platform.machine(), "macos": platform.mac_ver()[0],
            "passed": sorted(passed), "failed_or_skipped": sorted(failed),
            "recorded_elsewhere": sorted(set(rows) - passed - failed),
            "open": sorted(ids - set(rows)), "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="omit loopback networking")
    parser.add_argument("--json", type=Path, help="write a new evidence summary outside the checkout")
    parser.add_argument("--checker", type=Path, help="include the native Boolean proof checks with this antt-core")
    parser.add_argument("--preview", type=Path, help="replay standalone builds with the pinned preview archive")
    parser.add_argument("--contracts-only", action="store_true", help="run only the five native contract checks")
    args = parser.parse_args()
    if args.contracts_only and args.preview:
        parser.error("--contracts-only cannot include a preview")
    if args.contracts_only and not args.checker:
        parser.error("--contracts-only requires --checker")
    if args.json and (args.json.exists() or args.json.is_symlink()):
        parser.error("choose a new JSON path")
    report = run(args.offline, args.checker, args.contracts_only, args.preview)
    print(f'{len(report["passed"])}/{report["total"]} passed here, '
          f'{len(report["failed_or_skipped"])} selected checks failed or skipped')
    print("Other recorded checks", *report["recorded_elsewhere"])
    if args.json:
        with args.json.open("x") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
    return int(bool(report["failed_or_skipped"]))


if __name__ == "__main__":
    sys.exit(main())
