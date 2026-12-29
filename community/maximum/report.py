#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the seven-case comparison and print a local report for review."""
import argparse
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
FILES = ("maximum.c", "compare.c", "cases.tsv", "report.py")


def output(*args):
    try:
        return subprocess.check_output(args, cwd=HERE, text=True, stderr=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return ""


def revision():
    sha = output("git", "rev-parse", "--verify", "HEAD").strip()
    if not re.fullmatch("[0-9a-f]{40,64}", sha) or not output("git", "ls-files", "--error-unmatch", *FILES):
        return "Unavailable. Supply the revision you used."
    if output("git", "status", "--porcelain", "--", *FILES):
        sha += " (local changes, include the patch)"
    return sha


def instructions(binary):
    # Only include the linked function, never a tool header or path.
    if sys.platform == "darwin":
        data = output("otool", "-tvV", binary)
    elif sys.platform.startswith("linux"):
        data = output("objdump", "-d", "--no-show-raw-insn", binary)
    else:
        return None
    start = re.search(r"(?m)^(?:_maximum|[0-9a-f]+ <maximum>):[ \t]*\n", data)
    if not start:
        return None
    lines = []
    for line in data[start.end():].splitlines():
        # GNU objdump appends condition aliases, e.g. "cs // cs = hs, nlast".
        line = line.partition("//")[0]
        match = re.fullmatch(r"\s*[0-9a-f]+:?\s+([a-z][a-z0-9.,$%#() +\t\[\]*-]*)", line.rstrip())
        if not match:
            break
        op = " ".join(match[1].split())
        lines.append(op)
        if op.split()[0] in ("ret", "retq", "retl"):
            return "\n".join(lines)
        if len(lines) >= 24:
            break
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc", help="native C compiler name, e.g. clang or gcc")
    cc = parser.parse_args().cc
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._+-]*", cc):
        parser.error("use an executable name on PATH, without flags or directories")
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)
        for args in ([cc, "-std=c99", "-O2", "-c", "maximum.c", "-o", path / "max.o"],
                     [cc, "-std=c99", "compare.c", path / "max.o", "-o", path / "check"]):
            subprocess.run(args, cwd=HERE, check=True)
        with (HERE / "cases.tsv").open("rb") as cases:
            result = subprocess.run([path / "check"], cwd=path, stdin=cases,
                                    stdout=subprocess.PIPE, text=True)
        lines = result.stdout.splitlines()
        count = re.fullmatch("([0-7])/7 matched", lines[-1]) if lines else None
        if result.returncode not in (0, 1) or not count:
            sys.exit("No comparison result. Check cases.tsv and the program exit status.")
        matched = int(count[1])
        version = output(cc, "--version").splitlines()
        system = "macOS " + platform.mac_ver()[0] if sys.platform == "darwin" else platform.system() + " " + platform.release()
        print(f"{platform.machine()}, {system}, {version[0] if version else cc}")
        print("Revision:", revision())
        print(f"python3 -B community/maximum/report.py --cc {cc}")
        print(f"cases.tsv at -O2: {matched}/7 matched, {7 - matched} different, 0 skipped")
        if matched < 7:
            print("First difference:", lines[0])
        print("Linked maximum:")
        print(instructions(path / "check") or "Unavailable. Attach the function if you can.")
        return result.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as error:
        sys.exit(f"Build failed (exit {error.returncode}). Review the compiler diagnostics.")
    except OSError as error:
        sys.exit(f"Cannot build or run the comparison: {error.strerror}. Check the compiler and temporary directory.")
