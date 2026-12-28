#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check both source dependency walks against Linux bootstrap/steps.sh before compilation."""
import argparse
import json
from pathlib import Path
import subprocess

from capture import SHARED, compiler_id, handoff, inputs, plan, validate


def audit(tree):
    small, labels = inputs.plan(tree)
    shared = inputs.validate(small, labels)
    units = plan(tree)
    selected = validate(units, small, labels)
    common = SHARED.get(len(units), 80)
    if len(small) != common + 1 or shared != common:
        raise ValueError("unexpected Apple Silicon release graph")
    hashes = {}
    seen = set()
    for unit in units:
        directory = (tree / unit["source"]).parent
        for path in inputs.files(tree, directory, allow_links=True):
            name = path.relative_to(tree).as_posix()
            if name in seen:
                raise ValueError(f"source appears in two crate roots: {name}")
            seen.add(name)
            # inputs.files has confined the resolved target to the source tree.
            hashes[name] = handoff.digest(path.resolve(strict=True))
        if unit["source"] not in hashes:
            raise ValueError(f"missing entrypoint for {unit['name']}")
    identity = compiler_id(units, hashes)
    native = subprocess.check_output(
        ["bash", "-ec", "export RATTLE_BACKEND=aarch64; source bootstrap/steps.sh; hash_compiler"],
        text=True, cwd=tree, timeout=300).strip()
    if native != identity:
        raise ValueError(f"release source hash {native} differs from captured {identity}")
    source = next(u["source"] for u in units if u["name"] == "compiler_source")
    if (tree / source).read_bytes() != (
            f'#![dialect(Rust)]\npub const HASH: &[u8] = b"{identity}";\n').encode():
        raise ValueError("generated identifier differs")
    return {"compiler_id": identity, "bootstrap": len(small), "shared": shared,
            "optimizer": len(selected), "full": len(units), "files": len(seen),
            "compiled": False, "labels": labels}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="trusted rattle/ tree with all three generated sources")
    result = audit(parser.parse_args().tree.resolve(strict=True))
    print(json.dumps(result, indent=2))
