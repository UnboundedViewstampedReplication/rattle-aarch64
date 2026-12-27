# SPDX-License-Identifier: Apache-2.0
"""Complete generate.py's chip/user with the four other a64_linux.bzl overlays."""
import subprocess
from pathlib import Path

backend = Path("compiler/backend")
refine = backend / "refinement"
over = backend / "aarch64/proofs/refinement"
model = Path("../model")
for name, original, changes, folders in [
    ("words/src", refine/"model/words/src", None, [""]),
    ("process/src", refine/"model/process/src", over/"process", [""]),
    ("processor", refine/"x86", over/"x86", ["specs","lemmas","proofs"]),
    ("linux", refine/"linux", over/"linux", ["specs","lemmas","proofs"]),
]:
    dest = model/name
    dest.mkdir(parents=True, exist_ok=False)
    for base in (original,changes):
        if not base:
            continue
        for part in folders:
            for src in sorted((base/part).rglob("*.antt")):
                rel = src.relative_to(base)
                text = src.read_text()
                if name == "words/src":
                    if str(rel) in ("Proofs/Addresses.antt","Proofs/Sizes.antt","Proofs/Widths.antt"):
                        continue
                    if str(rel) == "Proofs.antt":
                        for sub in ("Addresses","Sizes","Widths"):
                            text = text.replace(f"pub mod {sub}\n","")
                (dest/rel).parent.mkdir(parents=True,exist_ok=True)
                (dest/rel).write_text(text)
    if changes:
        for patch in sorted(changes.rglob("*.antt.patch")):
            rel = patch.relative_to(changes).with_suffix("")
            subprocess.run(["patch","--batch","--quiet","-F0",dest/rel,patch],check=True)
with (model/"linux/specs/Lib.antt").open("a") as out:
    print("pub mod CallNumbers\npub mod ReadBack", file=out)
