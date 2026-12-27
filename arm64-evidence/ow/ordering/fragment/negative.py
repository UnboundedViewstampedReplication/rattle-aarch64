#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that changing the lowering invalidates the corresponding byte theorem."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

here = Path(__file__).resolve().parent
proof = (here / "src/Lower.antt").read_text()
manifest = json.loads((here / "antt-project.json").read_text())
manifest["mounts"] = {name: str((here / path).resolve()) for name, path in manifest["mounts"].items()}
for label, before, after, required in [
    ("missing-pre", "Barrier, Syscall, Barrier", "Syscall, Barrier", "service_words"),
    ("missing-post", "Barrier, Syscall, Barrier", "Barrier, Syscall", "service_words"),
    ("missing-guard", "Relative (BranchIfZero expected) 4, Atomic", "Atomic", "cas_words"),
    ("wrong-operand", "Relative (BranchIfZero expected) 4, Atomic",
     "Relative (BranchIfZero desired) 4, Atomic", "cas_words"),
]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "antt-project.json").write_text(json.dumps(manifest))
        (root / "src/Lib.antt").write_text("pub mod Lower\n")
        if proof.count(before) != 1:
            raise ValueError(before)
        (root / "src/Lower.antt").write_text(proof.replace(before, after))
        result = subprocess.run([os.environ.get("ANTT", "antt"), "check", "--no-cache", "-j", "3", "src"],
                                cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode != 1 or ("TypeMismatch: in `" + required + "`") not in result.stdout:
            raise RuntimeError(label + "\n" + result.stdout[:1400])
        print("PASS", label, "rejected by", required, flush=True)
