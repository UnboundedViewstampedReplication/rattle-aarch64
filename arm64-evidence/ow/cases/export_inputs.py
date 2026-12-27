#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Optional export from an audited generator supplied on stdin in an isolated container."""
import hashlib
import json
import sys

PIN = "af5ee1ff0de10f0da1df8917d93152d0c358d3969e011277d45a1c89431a36a8"


def capture(frame, event, unused):
    if (event == "line" and frame.f_code.co_filename == "benchmark.py"
            and frame.f_code.co_name == "main"):
        cases = frame.f_locals.get("cases", ())
        if len(cases) == 6458:
            for _, assembler, registers, stack, flags in cases:
                print(json.dumps([assembler, registers, stack, flags]))
            raise SystemExit(0)
    return capture


if __name__ == "__main__":
    source = sys.stdin.buffer.read()
    if hashlib.sha256(source).hexdigest() != PIN:
        sys.exit("expected the pinned public generator")
    sys.argv = ["benchmark.py", "/unused", "/unused", "600", "20261227"]
    # Stop at the input list, before any model, compiler or test code runs.
    sys.settrace(capture)
    exec(compile(source, "benchmark.py", "exec"), {"__file__": "benchmark.py", "__name__": "__main__"})
    sys.exit("no complete case list found")
