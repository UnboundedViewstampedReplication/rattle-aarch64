#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the pinned Reading files lesson on small inputs and check both output streams."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

from check import lessons

SHA256 = "5f19bc6da2134dd429ca66fca932c84c7ea967ff4dd5b1bd5d760ecf89dceaed"


def run(root, name, status, stdout=b"", stderr=b""):
    args = ["./reading_files"] + ([name] if name else [])
    result = subprocess.run(args, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    if status == 1:
        # Allow the underlying file or UTF-8 diagnostic to vary.
        stderr = re.escape(f"Cannot read {name}: ".encode()) + b".+\n"
    if (result.returncode != status or result.stdout != stdout
            or not re.fullmatch(stderr, result.stderr)):
        raise ValueError(f"unexpected result for {args}: {result}")
    message = (result.stdout or result.stderr).decode(errors="replace").strip()
    print(f"{name or '(no argument)'}: exit {status}, {message}")


def check(repo):
    row, = (item for item in lessons(repo) if item["slug"] == "reading-files")
    file, = row["files"]
    source = (file["code"] + "\n").encode("utf-8")
    if file["path"] != "src/main.rt" or hashlib.sha256(source).hexdigest() != SHA256:
        raise ValueError("unexpected source for the pinned Reading files lesson")

    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / "main.rt").write_bytes(source)
        subprocess.run(["rattle-mac", "main.rt", "--unproved", "-o", "reading_files"],
                       cwd=root, stdin=subprocess.DEVNULL, check=True, timeout=15)
        (root / "note.txt").write_bytes(b"hello\n")
        (root / "unicode.txt").write_bytes("éπ🌍".encode("utf-8"))  # Three characters, eight bytes.
        (root / "empty.txt").write_bytes(b"")
        (root / "invalid.txt").write_bytes(b"\xff")
        run(root, "note.txt", 0, (row["outcome"]["text"] + "\n").encode())
        run(root, "unicode.txt", 0, b"8 bytes\n")
        run(root, "empty.txt", 0, b"0 bytes\n")
        run(root, "missing.txt", 1)
        run(root, None, 2, stderr=b"Usage: reading_files PATH\n")
        run(root, "invalid.txt", 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local drpaneas/rattlebyexample repository")
    try:
        check(parser.parse_args().repo)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
