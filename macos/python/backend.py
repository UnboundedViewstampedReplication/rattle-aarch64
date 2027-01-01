# SPDX-License-Identifier: Apache-2.0
"""Minimal offline PEP 517 wheel backend for the Python tooling."""

from pathlib import Path
from rattle_py._wheel import write_wheel


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    files = {f"rattle_py/{p.name}": (p.read_bytes(), 0o644)
             for p in (Path(__file__).parent / "rattle_py").glob("*.py")}
    files["rattle_py/examples/scoreops.rt"] = (Path(__file__).with_name("scoreops.rt").read_bytes(), 0o644)
    lower = Path(__file__).resolve().parents[1] / "llvm/lower.py"
    if lower.is_file():
        files["rattle_py/_llvm_lower.py"] = (lower.read_bytes(), 0o644)
    macos = Path(__file__).resolve().parents[1]
    native = macos / "library/python/calls.py"
    if native.is_file():
        files["rattle_py/_native.py"] = (native.read_bytes(), 0o644)
    for part in ("live.py", "compare.py", "trials/trial.py", "trials/restrict.sb", "trace/sources.py",
                  "page/page.html", "page/*.py"):
        for path in macos.glob(part):
            if not path.name.startswith("test_"):
                files[f"rattle_py/_macos/{path.relative_to(macos)}"] = (path.read_bytes(), 0o644)
    return write_wheel(Path(wheel_directory), "rattle_arm64_py", "any", files).name
