# SPDX-License-Identifier: Apache-2.0
"""Exercise all three call paths from a fresh wheel on Apple Silicon."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

import test_discovery

HERE = Path(__file__).resolve().parent


def package(work):
    """Compile the existing Rattle example with the same Mac kit as the wheel."""
    from rattle_py._kit import discover
    prefix = discover()[0]
    sys.path.insert(0, str(HERE.parent))
    import cross
    project = HERE.parent / "library/python/shapes.crates"
    options = argparse.Namespace(compiler=prefix / "bin/rattle-host", library=prefix / "share/rattle/library",
                                 mode="--baseline", image=None)
    subprocess.run(cross.command(options, project, work), cwd=work, check=True)
    subprocess.run([sys.executable, "-IB", project.with_name("package.py"), project, "--name", "shapes",
                    "--assembly", work / "image.s", "-o", work / "shapes"], check=True)


def main():
    with tempfile.TemporaryDirectory(prefix="rattle modes ") as tmp:
        work = Path(tmp).resolve()
        package(work)
        test_discovery.installed(work / "shapes")


if __name__ == "__main__":
    main()
