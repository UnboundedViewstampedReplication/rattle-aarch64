#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the local argument against Apart.antt and the process separation lemmas."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[3] / "rattle"
SEPARATION = HERE.parent / "separation"


def main(source):
    antt = os.environ.get("ANTT", "antt")
    generated = Path(os.environ.get("APART_MOUNTS", RATTLE / "build/mounts")).resolve()
    base = json.loads((SEPARATION / "antt-project.json").read_text())
    mounts = {name: str((SEPARATION / path).resolve()) for name, path in base["mounts"].items()}
    mounts["ARMSeparation"] = str(SEPARATION)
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

        for name in ("a64_assembler", "a64_model"):
            mounts[f"Rattle.{name}"] = mount(f"Rattle.{name}", generated / name)
        # Keep a single assembler identity for the ownership selector and
        # the production Apart predicate even when using a separate build.
        for name, folder in (
            ("A64", RATTLE / "compiler/backend/aarch64/model/a64"),
            ("OrderedAtoms", HERE.parent / "atomic"),
            ("OrderedFragment", HERE.parent / "fragment"),
            ("OrderedSelector", HERE.parent / "selector"),
            ("ThreadOwners", HERE.parent / "owners"),
        ):
            target = project / name
            target.mkdir()
            shutil.copytree(folder / "src", target / "src")
            spec = json.loads((folder / "antt-project.json").read_text())
            spec["mounts"] = {key: mounts[key] for key in spec["mounts"]}
            (target / "antt-project.json").write_text(json.dumps(spec))
            mounts[name] = str(target)
        apart = project / "apart"
        specs = apart / "src/specs"
        specs.mkdir(parents=True)
        (apart / "src/Lib.antt").write_text("pub mod specs\n")
        (apart / "src/specs.antt").write_text("pub mod Apart\n")
        shutil.copyfile(RATTLE / "compiler/backend/aarch64/proofs/apart/specs/Apart.antt",
                        specs / "Apart.antt")
        for root, name in ((apart, "Mounted_apart"), (project, "OrderedApart")):
            config = {**base, "name": name, "mounts": {**mounts, "Rattle.apart": str(apart)}}
            (root / "antt-project.json").write_text(json.dumps(config))
        shutil.copytree(source, project / "src")
        subprocess.run([antt, "--version"], check=True)
        return subprocess.run([antt, "check", "-j", "3", "src/Lib.antt"], cwd=project).returncode


if __name__ == "__main__":
    sys.exit(main(HERE / "src"))
