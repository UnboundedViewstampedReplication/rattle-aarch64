# SPDX-License-Identifier: Apache-2.0
"""Read mixed .crates files in order, keeping foreign names out of Rattle interfaces."""
from pathlib import Path
import re
import shlex

import cross


def parse(project):
    crates, c, rust, cargo = [], [], {}, {}
    seen = set(cross.LIBRARY)
    rattle = seen.copy()
    for line, text in enumerate(project.read_text().splitlines(), 1):
        where = f"{project.name}:{line}"

        def source(name, *suffixes):
            path = (project.parent / Path(name).expanduser()).resolve()
            if not path.is_file() or path.suffix not in suffixes:
                raise ValueError(f"{where}: expected an existing {' or '.join(suffixes)} file: {name}")
            return path

        try:
            words = shlex.split(text, comments=True)
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
        if not words:
            continue
        if len(words) < 2:
            raise ValueError(f"{where}: expected NAME ROOT [DEPENDENCIES...]")
        name, root, *args = words
        if (not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name)
                or name in cross.RESERVED or name in seen):
            raise ValueError(f"{where}: invalid or duplicate crate name {name!r}")
        if root.startswith("c:"):
            files, flags = [source(root[2:], ".c")], []
            for arg in args:
                if arg.startswith("cflag=-") and len(arg) > 7:
                    flags.append(arg[6:])
                elif arg.endswith(".c") and "=" not in arg:
                    files.append(source(arg, ".c"))
                else:
                    raise ValueError(f"{where}: expected C file or cflag=-OPTION, got {arg!r}")
            c.extend((path, flags) for path in files)
        elif root.startswith("rust:"):
            if name in {"host", "target"}:
                raise ValueError(f"{where}: reserved Rust crate name {name!r}")
            if root.endswith("Cargo.toml"):
                path = source(root[5:], ".toml")
                if path.name != "Cargo.toml":
                    raise ValueError(f"{where}: expected Cargo.toml")
                entry = {"path": path.parent}
                for arg in args:
                    key, _, value = arg.partition("=")
                    if key in entry:
                        raise ValueError(f"{where}: repeated Cargo option {key!r}")
                    if key == "features" and all(value.split(",")):
                        entry[key] = value.split(",")
                    elif key == "default-features" and value in ("true", "false"):
                        entry[key] = value == "true"
                    elif key == "version" and value:
                        entry[key] = value
                    else:
                        raise ValueError(f"{where}: invalid Cargo option {arg!r}")
                cargo[name] = entry
            else:
                deps, edition = [], None
                for arg in args:
                    if re.fullmatch(r"edition=(2015|2018|2021|2024)", arg) and edition is None:
                        edition = arg[8:]
                    elif (arg in rust or arg in cargo) and arg not in deps:
                        deps.append(arg)
                    else:
                        raise ValueError(f"{where}: invalid Rust edition or dependency {arg!r}")
                rust[name] = (source(root[5:], ".rs"), edition or "2024", deps)
        else:
            if len(set(args)) != len(args) or not seen.issuperset(args):
                raise ValueError(f"{where}: repeated, unknown or out-of-order dependency")
            deps = ["core", *(d for d in args if d != "core" and d in rattle)]
            rattle.add(name)
            crates.append((name, source(root, ".rt", ".rs"), deps))
        seen.add(name)
    if not crates:
        raise ValueError("expected at least one Rattle crate")
    return crates, c, rust, cargo
