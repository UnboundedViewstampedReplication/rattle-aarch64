#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mount only the three virtual spec files needed for the selector proof."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
rattle = here.parents[3] / "rattle"
virtual = rattle / "compiler/backend/aarch64/virtual"
selector = here.parent / "selector"
manifest = json.loads((selector / "antt-project.json").read_text())
mounts = {k: str((selector / v).resolve()) for k, v in manifest["mounts"].items()}
mounts["OrderedSelector"] = str(selector)
antt = os.environ.get("ANTT", "antt")
with tempfile.TemporaryDirectory() as tmp:
    project = Path(tmp)
    assembler = project / "assembler"
    specs = assembler / "src/specs"
    specs.mkdir(parents=True)
    subprocess.run([sys.executable, "-B", virtual / "gen/generate_types.py", rattle, project / "gen"],
                   check=True, stdout=subprocess.DEVNULL)
    shutil.copyfile(project / "gen/types.antt", assembler / "src/types.antt")
    (assembler / "src/Lib.antt").write_text("pub mod types\npub mod specs\n")
    modules = ["Instructions", "Lanes", "Lowering"]
    (assembler / "src/specs.antt").write_text("".join(f"pub mod {m}\n" for m in modules))
    for module in modules:
        shutil.copyfile(virtual / f"specs/{module}.antt", specs / f"{module}.antt")
    for path, name, location in [(assembler, "Mounted_assembler", "."), (project, "OrderedLowering", str(assembler))]:
        config = {**manifest, "name": name, "mounts": {**mounts, "Rattle.assembler": location}}
        (path / "antt-project.json").write_text(json.dumps(config))
    shutil.copytree(here / "src", project / "src")
    subprocess.run([antt, "--version"], check=True)
    sys.exit(subprocess.run([antt, "check", "-j", "2", "src/Lib.antt"], cwd=project).returncode)
