#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""TCP and local sockets, pipes and their errors through libSystem's own functions, declared by the program.

  python3 -B macos/darwin-sockets/check.py PREFIX
"""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
NAMES = ["__error", "accept", "bind", "close", "connect", "getsockname", "listen", "pipe", "read", "recv", "send",
         "socket", "socketpair", "unlink", "write"]
spec = importlib.util.spec_from_file_location("darwin_check", HERE.parent / "darwin-files/check.py")
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    shared.check(HERE, NAMES, ["errno.h", "netinet/in.h", "stddef.h", "sys/socket.h", "sys/un.h"], "socketpair",
                 sys.argv[1])
