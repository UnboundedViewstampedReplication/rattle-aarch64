# SPDX-License-Identifier: Apache-2.0
"""Read a trusted standalone Maraca binary starter without editing it."""
import shutil
import sys
import tomllib


def prepare(root, work):
    with (root / "maraca.toml").open("rb") as f:
        manifest = tomllib.load(f)
    seed = manifest.get("seed")
    if (not isinstance(seed, dict) or seed.get("kind") != "bin"
            or not isinstance(seed.get("name"), str) or not seed["name"]):
        raise ValueError('expected a named [seed] with kind = "bin"')
    if manifest.get("dependencies", {}) != {} or set(manifest) - {"seed", "toolchain", "dependencies"}:
        raise ValueError("only standalone starters without dependencies or policies are supported")
    fields = {"name", "version", "edition", "kind", "description", "license", "repository", "keywords", "root"}
    toolchain = manifest.get("toolchain", {})
    if (seed.get("root", "src/main.rt") != "src/main.rt" or set(seed) - fields
            or not isinstance(toolchain, dict) or set(toolchain) - {"rattle", "require_proved"}):
        raise ValueError("expected a standard src/main.rt starter without custom build options")
    source = root / "src/main.rt"
    original = source.read_bytes()
    # Only the exact first line emitted by maraca new. Keep sibling modules,
    # specs and proofs beside the temporary root for checked app builds.
    if original.splitlines()[:1] == [b'#![targets("x86_64-linux")]']:
        print("Adding aarch64-linux to a temporary copy of src/main.rt", file=sys.stderr)
        for folder in ("src", "proofs", "specs", "lemmas"):
            if (root / folder).is_dir():
                shutil.copytree(root / folder, work / folder)
        source = work / "src/main.rt"
        source.write_bytes(original.replace(b'"x86_64-linux"', b'"x86_64-linux", "aarch64-linux"', 1))
    return source, seed["name"]
