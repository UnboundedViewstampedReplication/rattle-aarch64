#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check `verify.py` on the decision function of `checked/`, and that it refuses a wrong one and what
it can't check. Takes an installed kit:

  python3 macos/library/test_verify.py ~/rattle-kit
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOM = "size > capacity - used {"
WRONG = "size > capacity {"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    kit = sys.argv[1]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()

        def verify(name, change=None, manifest=None):
            sources = work / name
            shutil.copytree(HERE / "checked", sources)
            if change:
                old, new = change
                text = (sources / "policy.rt").read_text()
                if text.count(old) != 1:
                    sys.exit(f"FAIL nothing to plant for {name}")
                (sources / "policy.rt").write_text(text.replace(old, new))
            if manifest:
                (sources / "policy.crates").write_text(manifest)
            report = work / f"{name}-report"
            result = subprocess.run([sys.executable, "-B", HERE / "verify.py", kit,
                                     sources / "policy.crates", "-o", report],
                                    capture_output=True, text=True, timeout=3600)
            return result, report

        def require(what, holds, seen):
            if not holds:
                sys.exit(f"FAIL {what}: status {seen.returncode}\n{seen.stdout}{seen.stderr}")
            print(f"PASS {what}", flush=True)

        first, report = verify("right")
        require("the proofs of the decision function pass",
                first.returncode == 0 and (report / "result").read_text() == "passed\n"
                and (report / "goals.txt").read_text() == "", first)
        mir = (report / "mir/policy.mir").read_bytes()
        again, other = verify("again")
        require("a second run writes the same MIR",
                again.returncode == 0 and mir and (other / "mir/policy.mir").read_bytes() == mir, again)
        assumed = (report / "assumptions.txt").read_text()
        require("the assumptions name the export and the omitted modules",
                "calls decide with values" in assumed and "theorems of core leave out" in assumed, first)

        wrong, report = verify("wrong", (ROOM, WRONG))
        goals = (report / "goals.txt").read_text()
        require("a wrong function is refused, with its goal kept",
                wrong.returncode == 2 and (report / "result").read_text() == "failed\n"
                and "policy.rt" in goals and "used" in goals and not (report / "mir").exists(), wrong)

        for name, said, change, manifest in (
                ("requires", "can't be held", ("ensures {", "requires { used ≤ capacity }\n    ensures {"), None),
                ("u128", "no declaration for the type", ("limit: u64", "limit: u128"), None),
                ("main", "has a `main`", ("pub const ADMIT", "fn main() {}\n\npub const ADMIT"), None),
                ("dependency", "unknown or out-of-order dependency", None, "policy policy.rt tables\n")):
            refused, report = verify(name, change, manifest)
            require(f"refused before any proof: {name}",
                    refused.returncode == 1 and said in refused.stderr and not report.exists(), refused)


if __name__ == "__main__":
    main()
