# SPDX-License-Identifier: Apache-2.0
"""Translate a trusted local Maraca workspace into test plans, one per member."""
from pathlib import Path
import re

import cross


def table(base, name):
    value = base.get(name, {})
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a table")
    return value


def local(directory, relative, boundary):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError(f"expected a relative path under {boundary}")
    path = (directory / relative).resolve(strict=True)
    if not path.is_relative_to(boundary):
        raise ValueError(f"{path} leaves {boundary}")
    return path


def read(directory, boundary):
    path = local(directory, "maraca.toml", boundary)
    import tomllib
    with path.open("rb") as stream:
        return tomllib.load(stream)


def directories(root, spec):
    if set(spec) - {"members", "exclude"}:
        raise ValueError("unsupported workspace option")
    for key in ("members", "exclude"):
        if not isinstance(spec.get(key, []), list):
            raise ValueError(f"workspace.{key} must be a list")
    excluded = {local(root, x, root) for x in spec.get("exclude", [])}
    members = set()
    for entry in spec.get("members", []):
        if isinstance(entry, str) and entry.endswith("/*"):
            parent = local(root, entry[:-2], root)
            for path in parent.iterdir():
                if (path / "maraca.toml").is_file():
                    members.add(local(parent, path.name, root))
        else:
            members.add(local(root, entry, root))
    return sorted(members - excluded)


def workspace(root):
    manifest = read(root, root)
    if "workspace" not in manifest:
        return None
    paths = directories(root, table(manifest, "workspace"))
    if "seed" in manifest or "package" in manifest:
        paths = [root] + [path for path in paths if path != root]
    elif set(manifest) != {"workspace"}:
        raise ValueError("virtual root only accepts [workspace]")
    if not paths:
        raise ValueError("workspace has no members")
    packages, by_name, crates = {}, {}, set()
    for path in paths:
        data = read(path, root)
        if path == root:
            data.pop("workspace")
        fields = {"seed", "package", "toolchain", "dependencies", "dev-dependencies"}
        if set(data) - fields or ("seed" in data and "package" in data):
            raise ValueError(f"{path}: unsupported manifest options")
        tools = table(data, "toolchain")
        if set(tools) - {"rattle", "require_proved"} or tools.get("require_proved", False) is not False:
            raise ValueError(f"{path}: workspace tests do not check proofs or custom toolchain policies")
        seed = table(data, "seed" if "seed" in data else "package")
        allowed = {"name", "version", "edition", "kind", "description", "license", "repository",
                   "keywords", "authors", "root", "crate_name", "homepage", "documentation", "readme"}
        kind = seed.get("kind", "lib")
        if set(seed) - allowed or kind not in ("lib", "bin"):
            raise ValueError(f"{path}: expected a library or binary without extra build options")
        name = seed.get("name")
        crate = seed.get("crate_name") or name
        if (not isinstance(name, str) or not name or name in by_name or not isinstance(crate, str)
                or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", crate)
                or crate in cross.RESERVED or crate in cross.LIBRARY or crate in crates):
            raise ValueError(f"{path}: invalid or duplicate package or crate name")
        crates.add(crate)
        by_name[name] = path
        default = "main.rt" if kind == "bin" else "lib.rt"
        default = "src/" + default if (path / "src" / default).is_file() else default
        source = local(path, seed.get("root") or default, path)
        if source.suffix not in (".rt", ".rs") or not source.is_file():
            raise ValueError(f"{source}: expected an .rt or .rs crate root")
        # Keep target declarations intact. The test lister may accept a
        # single x86-only crate before the linker checks its target set.
        targets = re.search(r'^\s*#!\[targets\(([^)]*)\)\]', source.read_text(encoding="utf-8"), re.M)
        if targets and '"aarch64-linux"' not in targets[1]:
            raise ValueError(f"{source}: workspace tests require the aarch64-linux target")
        packages[path] = (crate, source, kind, table(data, "dependencies"), table(data, "dev-dependencies"))

    def plan(target):
        units, seen, pending = [], set(), set()

        def visit(path):
            if path in pending:
                raise ValueError(f"cyclic workspace dependency at {path}")
            if path in seen:
                return
            pending.add(path)
            crate, source, _, deps, test_deps = packages[path]
            if path == target:
                if deps.keys() & test_deps.keys():
                    raise ValueError(f"{path}: repeated test dependency")
                deps = {**deps, **test_deps}
            names = ["core", "std"]
            for name, spec in deps.items():
                if not isinstance(spec, dict) or set(spec) != {"path"}:
                    raise ValueError(f"{path}: {name} must be a local path dependency")
                child = local(path, spec["path"], root)
                if child != by_name.get(name) or packages[child][2] != "lib":
                    raise ValueError(f"{path}: {name} must name a workspace library at {child}")
                visit(child)
                names.append(packages[child][0])
            units.append((crate, source, names))
            pending.remove(path)
            seen.add(path)

        visit(target)
        return units, target

    return [plan(path) for path in paths]


def crates(source):
    """Test every crate, including only its actual dependencies."""
    result = []
    for unit in cross.project(source):
        needed = set(unit[2])
        for prior, _ in reversed(result):
            if prior[-1][0] in needed:
                needed.update(prior[-1][2])
        result.append(([prior[-1] for prior, _ in result if prior[-1][0] in needed] + [unit], source.parent))
    return result
