# SPDX-License-Identifier: Apache-2.0
"""Minimal offline PEP 517 wheel backend for the Python tooling."""

from pathlib import Path
from rattle_py._wheel import write_wheel


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    files = {f"rattle_py/{p.name}": (p.read_bytes(), 0o644)
             for p in (Path(__file__).parent / "rattle_py").glob("*.py")}
    return write_wheel(Path(wheel_directory), "rattle_py", "any", files).name
