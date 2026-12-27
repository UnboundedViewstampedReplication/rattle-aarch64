# SPDX-License-Identifier: Apache-2.0
"""Have the kernel of AnTT check generated lemmas, in a copy of this project that is removed after."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CHUNK = 50


def admit(antt, head, lemmas):
    """Stop unless antt admits each lemma. `head` has the `use` lines of the modules that they go in."""
    antt = str(Path(antt).resolve())
    parts = [lemmas[n:n + CHUNK] for n in range(0, len(lemmas), CHUNK)]
    # The project's mounts are relative, so the copy stands beside it.
    with tempfile.TemporaryDirectory(prefix="darwin-subset-", dir=HERE.parent) as folder:
        shutil.copytree(HERE / "src", Path(folder) / "src")
        shutil.copy(HERE / "antt-project.json", folder)
        with (Path(folder) / "src/Lib.antt").open("a") as lib:
            lib.writelines(f"pub mod Generated{n}\n" for n in range(len(parts)))
        for n, part in enumerate(parts):
            (Path(folder) / f"src/Generated{n}.antt").write_text(head + "\n" + "\n".join(part))

        def check(n):
            command = [antt, "check", "--no-cache", f"src/Generated{n}.antt"]
            return subprocess.run(command, cwd=folder, capture_output=True, text=True)

        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(check, range(len(parts))))
    for result, part in zip(results, parts):
        out = result.stdout + result.stderr
        said = re.search(r": (\d+) declaration\(s\) admitted, (\d+) rejected", out)
        if result.returncode or not said or (int(said[1]), int(said[2])) != (len(part), 0) or "ON TRUST" in out:
            raise SystemExit(out[-6000:])
