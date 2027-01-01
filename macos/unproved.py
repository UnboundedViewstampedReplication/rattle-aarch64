# SPDX-License-Identifier: Apache-2.0
"""What a script that wants an unchecked build passes to an installed rattle-mac.

A build checks proofs unless --unproved says not to. A kit from before that rule knows no such word, so it
gets nothing."""
from functools import lru_cache
from pathlib import Path
import subprocess


@lru_cache(maxsize=None)
def words(kit):
    said = subprocess.run([str(Path(kit) / "bin/rattle-mac"), "--help"], capture_output=True, text=True,
                          check=True).stdout
    return ("--unproved",) if "--unproved" in said else ()
