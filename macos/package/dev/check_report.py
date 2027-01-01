#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the installed report command on independent proof and test failures."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

EXAMPLE = Path(__file__).resolve().with_name("report-example")


def check(mac, root, case, old, new, proof, tests, marker):
    source = shutil.copytree(EXAMPLE, root / case)
    main = source / "main.rt"
    text = main.read_text()
    if text.count(old) != 1:
        raise ValueError(f"{case}: missing fixture line {old}")
    main.write_text(text.replace(old, new))
    job = subprocess.run([mac, "report", "--json", source / "app.crates"], cwd=root,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    row = json.loads(job.stdout)
    ok = proof == tests == "passed"
    if (job.returncode != int(not ok) or row["ok"] != ok or
            row["proof"]["status"] != proof or row["tests"]["status"] != tests or
            marker not in job.stderr):
        raise ValueError(f"{case}: {job.stdout}\n{job.stderr}")
    print(f"{case}: checked build {proof}, tests {tests}, exit {job.returncode}", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kit", type=Path)
    mac = cli.parse_args().kit.resolve(strict=True) / "bin/rattle-mac"
    with tempfile.TemporaryDirectory() as work:
        parent = Path(work)
        check(mac, parent, "original", "result ≡ 42", "result ≡ 42",
              "passed", "passed", "ok      app::check_answer")
        check(mac, parent, "false contract", "result ≡ 42", "result ≡ 43",
              "failed", "passed", "theorem failed")
        check(mac, parent, "wrong test", "answer(), 42", "answer(), 43",
              "passed", "failed", "FAILED  app::check_answer")
