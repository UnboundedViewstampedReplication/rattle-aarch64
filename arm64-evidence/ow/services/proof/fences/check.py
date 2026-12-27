#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the fenced syscall sequences against the runtime, ISA and Arm order."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[4] / "rattle"
SEPARATION = HERE.parents[2] / "ordering/separation"


def main(source):
    antt = os.environ.get("ANTT", "antt")
    generated = Path(os.environ.get("FENCE_MOUNTS", RATTLE / "build/mounts")).resolve()
    base = json.loads((SEPARATION / "antt-project.json").read_text())
    mounts = {name: str((SEPARATION / path).resolve()) for name, path in base["mounts"].items()}
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        # A separate build tree may contain its own copies of std and RattleIntegers.
        # Point the generated manifests at the same libraries as ARMSeparation.
        staged = {}

        def mount(name, path):
            if name in mounts:
                return mounts[name]
            if not name.startswith("Rattle."):
                return str(RATTLE / path.relative_to(generated.parent.parent))
            if name not in staged:
                output = project / name
                output.mkdir()
                staged[name] = str(output)
                config = json.loads((path / "antt-project.json").read_text())
                shutil.copytree(path / "src", output / "src")
                config["mounts"] = {key: mount(key, (path / rel).resolve())
                                    for key, rel in config["mounts"].items()}
                (output / "antt-project.json").write_text(json.dumps(config))
            return staged[name]

        for name in ("a64_assembler", "a64_model", "runtime"):
            mounts[f"Rattle.{name}"] = mount(f"Rattle.{name}", generated / name)
        backend = RATTLE / "compiler/backend/aarch64"
        routines = Path(mounts["Rattle.runtime"]) / "src/specs/Routines.antt"
        if routines.read_bytes() != (backend / "runtime/specs/Routines.antt").read_bytes():
            raise ValueError("regenerate the A64 runtime mount")
        apart = project / "apart"
        specs = apart / "src/specs"
        specs.mkdir(parents=True)
        (apart / "src/Lib.antt").write_text("pub mod specs\n")
        (apart / "src/specs.antt").write_text("pub mod Apart\npub mod Decoded\npub mod Suffices\n")
        for spec in ("Apart.antt", "Decoded.antt", "Suffices.antt"):
            shutil.copyfile(backend / "proofs/apart/specs" / spec, specs / spec)
        for root, name in ((apart, "Mounted_apart"), (project, "FencedCalls")):
            config = {**base, "name": name, "mounts": {**mounts, "Rattle.apart": str(apart)}}
            (root / "antt-project.json").write_text(json.dumps(config))
        shutil.copytree(source, project / "src")
        subprocess.run([antt, "--version"], check=True)
        return subprocess.run([antt, "check", "-j", "3", "src/Lib.antt"], cwd=project).returncode


if __name__ == "__main__":
    sys.exit(main(HERE / "src"))
