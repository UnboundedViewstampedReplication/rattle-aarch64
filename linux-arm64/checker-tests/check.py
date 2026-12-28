#!/usr/bin/env python3
"""Runs AnTT's unit tests on AArch64 Linux, or on a Mac twice: from a case-sensitive scratch volume
and from the disk's own file system. See README.md."""

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(source, temporary, target, filters):
    """One `cargo test` of the unit tests, and what it said of them."""
    environment = dict(os.environ, TMPDIR=str(temporary / "tmp"), ANTT_CACHE_DIR=str(temporary / "cache"),
                       CARGO_TARGET_DIR=str(target), CARGO_PROFILE_DEV_DEBUG="0", CARGO_PROFILE_TEST_DEBUG="0",
                       CARGO_INCREMENTAL="0")
    (temporary / "tmp").mkdir()
    (temporary / "cache").mkdir()
    command = ["cargo", "test", "--no-fail-fast", "--workspace", "--lib", "--", *filters]
    log = temporary / "log"
    with open(log, "w") as out:
        code = subprocess.run(command, cwd=source, env=environment, stdout=out, stderr=subprocess.STDOUT).returncode
    text = log.read_text(errors="replace")
    counts = re.findall(r"^test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored", text, re.M)
    if not counts:
        sys.exit(f"no test ran; the end of {log}:\n" + text[-3000:])
    passed, failed, ignored = (sum(int(c[i]) for c in counts) for i in range(3))
    names = set(re.findall(r"^test (\S+) \.\.\. FAILED", text, re.M))
    print(f"{source}: exit {code}; {len(counts)} test programs, {passed} passed, {failed} failed, "
          f"{ignored} ignored; log {log}")
    return code, names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("filters", nargs="*", help="run only the tests whose names hold one of these")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="antt-unit-")).resolve()

    if platform.system() == "Linux":
        code, failed = run(ROOT / "antt", work, work / "target", args.filters)
        for name in sorted(failed):
            print(f"failed: {name}")
        print(f"kernel {os.uname().release}, {platform.machine()}, {os.sysconf('SC_PAGE_SIZE')}-byte pages")
        sys.exit(code)

    volume, own = work / "volume", work / "own"
    volume.mkdir()
    own.mkdir()
    subprocess.run(["hdiutil", "create", "-size", "2g", "-type", "SPARSE", "-fs", "Case-sensitive APFS",
                    "-volname", "antt-case", str(work / "image")], check=True, capture_output=True)
    subprocess.run(["hdiutil", "attach", str(work / "image.sparseimage"), "-mountpoint", str(volume),
                    "-nobrowse"], check=True, capture_output=True)
    try:
        found = {}
        for label, place in [("case-sensitive", volume), ("default", own)]:
            shutil.copytree(ROOT / "antt", place / "antt", ignore=shutil.ignore_patterns("target"))
            found[label] = run(place / "antt", place, work / f"target-{label}", args.filters)
            if (place / "log").exists():
                shutil.copy(place / "log", work / f"{label}.log")
    finally:
        subprocess.run(["hdiutil", "detach", str(volume)], check=True, capture_output=True)
    sensitive, default = found["case-sensitive"][1], found["default"][1]
    for label, names in [("on both", sensitive & default), ("only case-sensitive", sensitive - default),
                         ("only default", default - sensitive)]:
        for name in sorted(names):
            print(f"failed {label}: {name}")
    print(f"macOS {platform.mac_ver()[0]}; logs in {work}")
    sys.exit(1 if sensitive or default else 0)


if __name__ == "__main__":
    main()
