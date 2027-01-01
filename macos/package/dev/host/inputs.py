#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
r"""Stage trusted source inputs for the hosted proof tools in a fresh kit.

  python3 macos/package/dev/host/inputs.py PREFIX \
      --sources SOURCES --generation GENERATION/generation.json

SOURCES is the exact prepared Rattle source tree supplied to the compiler
generation. The matching checkout must include antt, x86-model and rattle.
Use --repository ROOT when running from a different checkout.

The generation receipt checks seven crates' src trees, their BUILD files,
the generated logic manifest and hello.rt. That manifest checks 37 libraries.
The five additional logic libraries, specs, proofs and copy.core.antt come
from the trusted checkout. Their inclusion does not establish a proof.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile


CRATES = ("core", "os", "access", "global", "alloc", "heap", "std")
EXTRAS = ("text", "RattleChecker", "RattleLinuxDescriptors", "RattleReordering",
          "RattleLinuxHost")
HASHES = "build/compiler/proving/logic-hashes/src/lib.rt"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, expected=None, *, checkout=None):
    if checkout:
        # The checkout intentionally symlinks vendored modules. Materialize
        # only files resolving inside the checkout, never symlinks in the kit.
        target = path.resolve(strict=True)
        require(target.is_relative_to(checkout), f"input leaves checkout at {path}")
        path = target
    require(path.is_file() and not path.is_symlink() and path.resolve() == path,
            f"expected a regular file at {path}")
    data = path.read_bytes()
    if expected is not None:
        require(digest(data) == expected, f"source hash mismatch for {path}")
    return data


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def files(root, suffix):
    require(root.is_dir() and not root.is_symlink(), f"missing directory {root}")
    result = []
    for path in root.rglob("*"):
        require(not path.is_symlink() or path.is_file(), f"invalid source link {path}")
        if (not suffix or path.suffix == suffix) and path.is_file():
            result.append(path.relative_to(root).as_posix())
    require(result, f"no {suffix} files under {root}")
    return sorted(result)


def libraries(root, repo, sources, recorded):
    count = proofs = 0
    for name in CRATES:
        folder = Path("library") / name
        build = (folder / "BUILD.bazel").as_posix()
        write(root / build, read(repo / "rattle" / build, recorded[build]))
        src = folder / "src"
        names = files(repo / "rattle" / src, "")
        keys = {(src / file).as_posix() for file in names}
        require(keys == {k for k in recorded if k.startswith(f"{src}/")},
                f"{name} source list differs from generation")
        for key in sorted(keys):
            data = read(sources / key, recorded[key])
            require(read(repo / "rattle" / key, checkout=repo) == data, f"checkout differs at {key}")
            write(root / key, data)
            count += 1
        for part in ("specs", "proofs"):
            src = repo / "rattle" / folder / part
            if name == "access" and part == "proofs" and not src.exists():
                continue  # This crate currently supplies only specs.
            for file in files(src, ".antt"):
                write(root / folder / part / file, read(src / file, checkout=repo))
                proofs += 1
    return count, proofs


def call_table(repo, output):
    """Match bootstrap/steps.sh and logic/linux/table/call_table.bzl."""
    lock = read(repo / "rattle/logic/linux/table/model.lock")
    headers = bytearray()
    children = {}
    for line in lock.decode().splitlines():
        expected, file = line.split()
        path = Path(file)
        require(not path.is_absolute() and ".." not in path.parts and
                len(path.parts) >= 4 and path.suffix == ".antt", "invalid model path")
        module = Path(*path.parts[3:])
        data = read(repo / "x86-model" / path, checkout=repo)
        header = re.match(rb"^-- Copyright [^\r\n]*\n(?:--(?: [^\r\n]*)?\n)*?"
                          rb"-- (?:SPDX-License-Identifier: |Modified by )[^\r\n]*\n", data)
        notice = header.group() if header else b""
        body = data[len(notice):]
        require(digest(body) == expected, f"model lock mismatch for {file}")
        headers.extend(f"{module}:\n".encode() + notice + b"\n")
        write(output / module, re.sub(rb"\bX86(?:User)?\.([A-Z])", rb"RattleCallTable.\1", body))
        parent = output
        for part in module.with_suffix("").parts:
            children.setdefault(parent, {})[part] = None
            parent /= part
    for parent, items in children.items():
        if not parent.with_suffix(".antt").exists():
            write(parent / "Lib.antt", "".join(f"pub mod {p}\n" for p in items).encode())
    return headers


def logic(root, repo, sources, recorded, tmp):
    raw = read(sources / HASHES, recorded[HASHES])
    match = re.search(rb'pub const HASHES: &str = "([^"]+)"', raw)
    require(match, "missing generated logic hashes")
    pins = {}
    for line in match[1].decode().splitlines():
        name, expected, *modules = line.split()
        require(name not in pins and modules, f"duplicate or empty logic library {name}")
        pins[name] = (expected, modules)

    bazel = read(repo / "rattle/bazel/BUILD.bazel").decode()
    labels = {name: label for label, name in
              re.findall(r'"//([a-zA-Z0-9_:/-]+)": "(\w+)"', bazel)}
    require(tuple(labels) == (*pins, *EXTRAS) and len(labels) == 42,
            "unexpected logic order or library set")
    table = tmp / "table"
    write(root / "call-table-headers.txt", call_table(repo, table))
    manifest = []
    for name, label in labels.items():
        if label == "logic/linux/table":
            src = table
        elif name in ("std", "native", "reals", "text"):
            directory = {"std": "", "text": "native-text"}.get(name, name)
            src = repo / "antt/lib" / directory / "src"
        elif label.startswith("antt:"):
            src = repo / "antt/port" / name / "src"
        else:
            require(label.startswith("logic/"), f"unexpected logic label {label}")
            src = repo / "rattle" / label / "src"
        modules = files(src, ".antt")
        if name in pins:
            require(pins[name][1] == modules, f"module list differs for {name}")
        data = bytearray()
        for module in modules:
            contents = read(src / module, checkout=repo if src != table else None)
            write(root / name / module, contents)
            data.extend(contents + b"\0")
        value = digest(len(data).to_bytes(8, "little") + data)
        if name in pins:
            require(value == pins[name][0], f"logic hash mismatch for {name}")
        manifest.append(" ".join([name, value, *modules]) + "\n")
    write(root / "hashes", "".join(manifest).encode())
    return len(manifest)


def stage(prefix, repo, sources, generation):
    report = json.loads(read(generation.resolve(strict=True)))
    require(report["format"] == 1 and report["status"] == "complete" and
            report["crates"] == len(report["units"]), "expected a complete compiler generation")
    require(all(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
                for section in ("sources", "host") for value in report[section].values()),
            "invalid generation digests")
    repo = repo.resolve(strict=True)
    sources = sources.resolve(strict=True)
    prefix = prefix.resolve()
    target = prefix / "share/rattle"
    require(not target.exists() and not target.is_symlink() and not target.parent.is_symlink(),
            "choose a prefix with no share/rattle")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        tmp = Path(scratch)
        root = tmp / "rattle"
        code, proofs = libraries(root, repo, sources, report["sources"])
        count = logic(root / "logic", repo, sources, report["sources"], tmp)
        write(root / "hello.rt", read(repo / "macos/hello.rt", report["host"]["macos/hello.rt"]))
        write(root / "copy.core.antt", read(repo / "macos/proofs/copy.core.antt"))
        root.rename(target)
    print(f"Staged {code} library source tree files, {proofs} specs and proof files, {count} logic libraries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--generation", type=Path, required=True)
    parser.add_argument("--repository", type=Path, default=Path(__file__).resolve().parents[4])
    args = parser.parse_args()
    try:
        stage(args.prefix, args.repository, args.sources, args.generation)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"inputs: {error}\n")
