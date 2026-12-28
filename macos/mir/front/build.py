#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compiles the MIR of the front end's crates with the installed compiler.

usage: build.py FOLDER

Writes each crate's MIR into FOLDER, and FOLDER/files.json, the list of them.
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import programs

# The crates that an AArch64 build replaces, by folder.
TWINS = {}
for line in (programs.RATTLE / "compiler/backend/aarch64/overlay").read_text().splitlines():
    if line and not line.startswith("#"):
        folder, twin = line.split()
        TWINS[programs.RATTLE / folder] = programs.label("//" + twin, programs.RATTLE)

plain_label = programs.label


def label(text, package):
    path, name = plain_label(text, package)
    twin = TWINS.get(path)
    return twin if twin and (twin[0] / "BUILD.bazel").exists() else (path, name)


# The table code's listings are printed by a proof tool that isn't needed to
# check or lower a program, only to write machine code. The front end writes
# none, so its copy of that crate is empty.
def stub_listings(package, folder):
    text = (package / "line.rt").read_text()
    text += "pub const COUNT: u8 = 0;\npub const GROUP_SIZE: u8 = 1;\npub const BUILT_IN_BYTES: &[u8] = &[];\n"
    text += "".join(f"pub const GROUP_{n}: &[&[Line]] = &[];\n" for n in range(8))
    (folder / "listings.rt").write_text(text)
    return folder / "listings.rt"


# The crate that holds a hash of the compiler's source, which a build system
# computes. It goes into the files' headers.
def source_hash(folder):
    (folder / "source-hash.rt").write_text('#![dialect(Rust)]\npub const HASH: &[u8] = b"front";\n')
    return folder / "source-hash.rt"


def main():
    folder = pathlib.Path(sys.argv[1]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    programs.label = label
    plain_crate_of = programs.crate_of

    def crate_of(package, name):
        for rule, kwargs in programs.declarations(package):
            if rule == "printed_crate" and kwargs.get("name") == name:
                return {"deps": kwargs["deps"], "root": stub_listings(package, folder)}
        if name == "compiler_source":
            return {"root": source_hash(folder)}
        return plain_crate_of(package, name)

    programs.crate_of = crate_of
    build = programs.Build(folder)
    below = []
    for dep in ("//compiler/cli", "//compiler/pool"):
        path, name = label(dep, HERE)
        below += build.crate(path, name, programs.crate_of(path, name))
    below = list(dict.fromkeys([*below, "std"]))
    build.step("mir", "front", HERE / "main.rt", below, folder / "front.mir")
    build.files.append(["front", str(folder / "front.mir")])
    (folder / "files.json").write_text(json.dumps(build.files))
    print(f"{len(build.files)} crates")


if __name__ == "__main__":
    try:
        main()
    except programs.Cannot as why:
        sys.exit(str(why))
