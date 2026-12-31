#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the Functions lesson and check why rattle-mac refuses the reversed comparison."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

REV = "9134a74ce0c38f2eff424023d7138f126b6b898f"
SHA256 = "995e7b7f760ead158d94f18e7ae68aac8a024cd52e203af44becff2ab752786c"
MIR = "Program MIR checked."
WITNESS = ("`Prim.Native.Nat.min known.args.a known.args.b` = `0`, "
           "`known.args.a` = `1`, `known.args.b` = `0`, `known.if-a-b.value` = `1`")


def lesson(repo):
    blob = subprocess.check_output(["git", "--no-replace-objects", "-C", repo, "show",
                                    f"{REV}:content/intro.json"], timeout=15)
    row, = (item for item in json.loads(blob) if item["slug"] == "functions")
    file, = row["files"]
    source = (file["code"] + "\n").encode("utf-8")
    if file["path"] != "src/main.rt" or hashlib.sha256(source).hexdigest() != SHA256:
        raise ValueError("unexpected source for the pinned Functions lesson")
    return source


def build(root, source):
    (root / "main.rt").write_bytes(source)
    return subprocess.run(["rattle-mac", "main.rt", "-o", "app"], cwd=root,
                          stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                          timeout=300)


def check(repo):
    source = lesson(repo)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        print("Checking smaller(a, b) against min a b...", flush=True)
        good = build(root, source)
        if good.returncode or MIR not in good.stderr:
            raise ValueError(f"expected a checked build\n{good.stderr}")
        output = subprocess.check_output([root / "app"], cwd=root, timeout=5)
        if output != b"Limit: 8\n":
            raise ValueError(f"unexpected program output {output!r}")
        print("Program MIR checked. The Mac executable is outside the proof.")
        print(output.decode(), end="", flush=True)

        edited = root / "edited"
        edited.mkdir()
        bad = build(edited, source.replace(b"if a < b", b"if a > b", 1))
        expected = ("error: `smaller` has goals", "⟦result ≡ min a b⟧",
                    "The hypotheses hold, and the goal fails", WITNESS)
        if (bad.returncode != 1 or (edited / "app").exists() or MIR in bad.stderr
                or not all(text in bad.stderr for text in expected)):
            raise ValueError(f"expected a counterexample for smaller(1, 0)\n{bad.stderr}")
        print("Rejected 'a > b'. For a = 1 and b = 0 the edit gives 1, but min is 0.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local drpaneas/rattlebyexample repository")
    try:
        check(parser.parse_args().repo)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
