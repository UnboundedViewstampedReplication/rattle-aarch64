#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the legacy driver patch without a compiler or either shared library."""

import ctypes
import hashlib
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace

if len(sys.argv) != 2 or not __debug__:
    sys.exit("usage: python3 -IB test-driver.py UVR_REPO")
path = "rattle/comparison-arm64/test_comparison.py"
original = subprocess.check_output(["git", "-C", sys.argv[1], "show", "HEAD:" + path])
if hashlib.sha256(original).hexdigest() != "cb39c20503671cb713139a3440194842e3b8ffc653d98b9f43abbe408590b164":
    sys.exit("expected the original comparison driver from 9858967 or bc4a19a")

with tempfile.TemporaryDirectory() as work:
    driver = Path(work) / path
    driver.parent.mkdir(parents=True)
    driver.write_bytes(original)
    patch = Path(__file__).resolve().with_name("client-abi.patch")
    subprocess.run(["git", "apply", patch], cwd=work, check=True)
    updated = driver.read_bytes()
    for start, end in [(b"class RustWorld:", b"class RattleWorld:"), (b"class ComparisonTests(", b'if __name__')]:
        assert original[original.index(start):original.index(end)] == updated[updated.index(start):updated.index(end)]
    api = SimpleNamespace(**runpy.run_path(str(driver)))

assert sum(name.startswith("test_") for name in vars(api.ComparisonTests)) == 8
assert [ctypes.sizeof(t) for t in (api.Operation, api.Entry, api.ClientMember, api.Voted)] == [16, 32, 24, 40]
members = api.member_array([api.Member(n, 1) for n in (0, 0, 2)])
assert [(m.system, m.node, m.weight) for m in members] == [(1, 0, 1), (2, 0, 1), (3, 2, 1)]

# A conflicting vote changes only the payload. Keep both opaque IDs fixed.
at = api.Ballot(1, 0)
entry = api.Entry(1, at, 65)
vote = api.Voted(0, 1, at, 66)
assert bytes(entry) == struct.pack("<QIIQQ", 1, 1, 0, 0, 65)
assert bytes(vote) == struct.pack("<QQIIQQ", 0, 1, 1, 0, 0, 66)
world = SimpleNamespace(count=3, call=lambda name, frame: (name, frame))
assert api.RattleWorld.accept(world, 1, 65) == ("uvr_accept", struct.pack("<QQIIQQ", 0, 1, 1, 0, 0, 65))
print("PASS: RustWorld and 8 scenarios unchanged, client layouts and conflicting payload checked")
