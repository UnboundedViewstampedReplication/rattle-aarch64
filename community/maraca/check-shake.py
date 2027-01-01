#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the optional adapter with a fresh stock starter and one wrong answer."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
COMPILER = "19244d8fb5cd976d070f26d284d96d2006d1ddbcb8a0aa39238a95c17826b86c"
TEST = "hello_rattle::test_checked_add"


def run(root, *args, status=0):
    result = subprocess.run(args, cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    print(result.stdout, end="")
    if result.returncode != status:
        raise SystemExit(f"{args} returned {result.returncode}, expected {status}")
    return result.stdout


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def check(work):
    version = run(work, "maraca", "--version")
    require(version.strip() == "maraca 0.1.36", "Expected stock Maraca 0.1.36")
    run(work, "maraca", "new", "hello_rattle", "--bin")
    seed = work / "hello_rattle"
    record = (HERE / "same-starter.txt").read_text()
    hashes = re.findall(r"^([0-9a-f]{64})  \./(\S+)$", record, re.M)
    originals = {name: (seed / name).read_bytes() for _, name in hashes}
    require(len(originals) == 7, "Missing starter pins")
    for digest, name in hashes:
        require(sha256(originals[name]).hexdigest() == digest, f"Starter changed: {name}")

    for wrong in (False, True):
        # Start each case without generated files or cached test binaries.
        project = work / ("wrong" if wrong else "right") / seed.name
        files = originals.copy()
        if wrong:
            old = b"checked_add(i64::MAX, 1), None"
            require(files["src/main.rt"].count(old) == 1, "Missing overflow test")
            new = b"checked_add(i64::MAX, 1), Some(0)"
            files["src/main.rt"] = files["src/main.rt"].replace(old, new)
        for name, data in files.items():
            path = project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        output = run(work, "bash", HERE / "shake.sh", "--also-rattle-mac", project,
                     status=int(wrong))
        require("MARACA VERIFICATION CERTIFICATE" in output, "No certificate")
        require(f"compiler sha256  : {COMPILER}" in output, "Unexpected Maraca compiler")
        if wrong:
            require("NOT VERIFIED" in output and f"FAILED  {TEST}" in output
                    and "Additional Mac tests" not in output, "Expected Maraca rejection")
            # A failed shake must stop the adapter. Run the other test independently.
            mac = run(project, "rattle-mac", "test", status=1)
            require(f"FAILED  {TEST}: panicked" in mac, "Expected Mac rejection")
        else:
            certificate, marker, mac = output.partition("Additional Mac tests")
            require(marker and "partial_functional" in certificate
                    and "MARACA VERIFICATION CERTIFICATE" in certificate
                    and "tests passed     : 1" in certificate
                    and f"ok      {TEST}" in mac, "Expected Maraca then Mac success")
        for name, data in files.items():
            require((project / name).read_bytes() == data, f"Modified starter file: {name}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(work))
    print("Both runners accepted the starter and rejected the wrong answer.")
