#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a trusted program's MIR and run its tests separately, even if the build fails.

The Mac executable and the test harness are outside the program proof.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def phase(name, command):
    print(f"== {name} ==", file=sys.stderr, flush=True)
    try:
        job = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as error:
        print(error, file=sys.stderr)
        return dict(status="error", exit=None)
    sys.stderr.buffer.write(job.stdout)
    sys.stderr.flush()
    result = dict(status="failed", exit=job.returncode)
    if name == "proof":
        result["mir_checked"] = any(line.startswith(b"Program MIR checked.")
                                    for line in job.stdout.splitlines())
        if job.returncode == 0:
            result["status"] = "passed" if result["mir_checked"] else "no_verdict"
    elif job.returncode == 0:
        counts = re.search(rb"(?:^|\n)(\d+) passed, 0 failed, (\d+) ignored\s*\Z", job.stdout)
        result["status"] = "no_tests"
        if counts:
            result.update(passed=int(counts[1]), ignored=int(counts[2]))
            if result["passed"]:
                result["status"] = "passed"
    return result


def main():
    parser = argparse.ArgumentParser(prog="rattle-mac report", description=__doc__, allow_abbrev=False)
    parser.add_argument("input", type=Path, help="a .rt program or a .crates project with a main")
    parser.add_argument("--json", action="store_true", help="write the summary as JSON on stdout")
    parser.add_argument("--workspace", action="store_true", help="test all crates instead of just the last")
    args = parser.parse_args()
    source = args.input.resolve()
    if not source.is_file() or source.suffix not in (".rt", ".crates"):
        parser.error("select an existing .rt or .crates file")
    if args.workspace and source.suffix != ".crates":
        parser.error("--workspace requires a .crates file")
    mac = Path(__file__).resolve().parents[4] / "bin/rattle-mac"
    with tempfile.TemporaryDirectory() as work:
        proof = phase("proof", [mac, source, "--prove", "-o", Path(work) / "program"])
    tests = phase("tests", [mac, "test", source] + (["--workspace"] if args.workspace else []))
    ok = proof["status"] == tests["status"] == "passed"
    if args.json:
        print(json.dumps(dict(proof=proof, tests=tests, ok=ok)))
    else:
        print(f"Checked build (program MIR): {proof['status']}")
        print(f"Tests (unproved): {tests['status']}")
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
