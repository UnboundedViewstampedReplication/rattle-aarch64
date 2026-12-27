# SPDX-License-Identifier: Apache-2.0
"""Discharge a universally closed implication and require reachable premises."""
from pathlib import Path
import z3 as z

ROOT = Path(__file__).resolve().parents[3]
MINI = ROOT / "rattle/bootstrap/aarch64"
ARM = ROOT / "rattle/compiler/backend/aarch64"


def prove(name, hypotheses, *conclusions):
    if not conclusions:
        raise ValueError("empty conclusion")
    s = z.Solver()
    s.set(timeout=30000)
    s.add(*hypotheses)
    if s.check() != z.sat:
        raise ValueError(f"{name}: unreachable premises or unknown")
    s.add(z.Not(z.And(*conclusions)))
    r = s.check()
    if r != z.unsat:
        raise ValueError(f"{name}: {s.model() if r == z.sat else s.reason_unknown()}")
    print(f"UNSAT negation, SAT premises   {name}")


def anchor(path, *patterns):
    text = " ".join(path.read_text().split())
    for pattern in patterns:
        if pattern not in text:
            raise ValueError(f"review model against changed {path.name}: {pattern}")
