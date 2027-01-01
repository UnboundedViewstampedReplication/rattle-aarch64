#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The monotonic clock and a signal in a child through libSystem's own functions, declared by the program.

  python3 -B macos/darwin-clocks/check.py PREFIX
"""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
NAMES = ["__error", "_exit", "clock_gettime", "fork", "kill", "nanosleep", "raise", "sigpending", "sigprocmask",
         "sigwait", "waitpid"]
spec = importlib.util.spec_from_file_location("darwin_check", HERE.parent / "darwin-files/check.py")
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    shared.check(HERE, NAMES, ["errno.h", "signal.h", "stddef.h", "sys/types.h", "time.h"], "sigwait", sys.argv[1])
