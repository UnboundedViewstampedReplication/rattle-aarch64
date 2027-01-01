#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build examples/ray_tracer/demo as a signed Mac program with a native hosted compiler. No theorem covers it.

The crates, their dependencies and the options come from the example's own BUILD.bazel files.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]
ROOT = MAC.parent / "rattle"
sys.path.insert(0, str(MAC))
import cross
import macho

DEMO = "//examples/ray_tracer/demo"
RULES = ("rattle_library", "rattle_binary", "alias")
# The example's own options are for O3, so None leaves them to its BUILD.bazel file.
LEVELS = {"baseline": ["--baseline"], "quick": [], "O3": None}
# What says how to prove a crate, or which steps Bazel runs first. A build from source has no use for it.
NOT_CODE = {"const_eval", "large", "needs_type_depth", "sliced", "tags", "target_compatible_with",
            "unproved", "visibility"}


def value(node, names):
    """An attribute's value, where `select` takes the default, as with no --define."""
    if isinstance(node, ast.Name):
        return names[node.id]
    if isinstance(node, ast.List):
        return [value(it, names) for it in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "select":
        return ast.literal_eval(node.args[0])["//conditions:default"]
    return ast.literal_eval(node)


def targets(package):
    """The crates and aliases of one BUILD.bazel file: each one's rule and attributes, by name."""
    names, found = {}, {}
    for node in ast.parse((ROOT / package / "BUILD.bazel").read_text(encoding="utf-8")).body:
        call = node.value if isinstance(node, ast.Expr) else None
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
            continue
        if call.func.id == "load" and ast.literal_eval(call.args[0]).startswith("//examples/"):
            folder, _, file = ast.literal_eval(call.args[0])[2:].partition(":")
            for it in ast.parse((ROOT / folder / file).read_text(encoding="utf-8")).body:
                if isinstance(it, ast.Assign):
                    names[it.targets[0].id] = value(it.value, names)
        elif call.func.id in RULES:
            attributes = {it.arg: value(it.value, names) for it in call.keywords}
            found[attributes.pop("name")] = (call.func.id, attributes)
    return found


def crates(label=DEMO):
    """Every crate that a label needs, dependencies first: its folder, its direct dependencies and its attributes."""
    found, cache = {}, {}

    def visit(label):
        package, _, name = label.removeprefix("//").partition(":")
        name = name or package.rpartition("/")[2]
        rule, attributes = cache.setdefault(package, targets(package))[name]
        if rule == "alias":
            return visit(attributes["actual"])
        if name in found:
            if found[name][0] != package:
                raise ValueError(f"two crates are named {name}")
            return name
        # rattle_library and rattle_binary add core to each crate but itself.
        labels = ["//library/core"] if attributes.get("uses_core", True) else []
        deps = [visit(it) for it in labels + attributes.get("deps", [])]
        rest = {k: v for k, v in attributes.items() if k not in NOT_CODE | {"deps", "uses_core"}}
        found[name] = (package, deps, rest)
        return name

    visit(label)
    return found


def options(attributes, level="O3"):
    """The words that rattle/bazel/rules.bzl makes of a program's attributes, unless the level has its own."""
    rest = dict(attributes)
    words = ["-O3"] if rest.pop("o3", False) else []
    words += ["--whole-program"] if rest.pop("whole_program", False) else []
    words += [] if rest.pop("fallback", True) else ["--no-fallback"]
    if rest.pop("processor", "") or rest:
        raise ValueError(f"no known option for {attributes}")
    return words if LEVELS[level] is None else LEVELS[level]


def command(compiler, output, threads, level="O3"):
    found = crates()
    name = list(found)[-1]
    roots = []
    for crate, (package, deps, attributes) in found.items():
        if crate != name and attributes:
            raise ValueError(f"no known option for {crate}: {attributes}")
        main = "main.rt" if crate == name else "lib.rt"
        roots.append(f"{crate}=" + ",".join([str(ROOT / package / "src" / main), *deps]))
    library = [crate for crate, (package, _, _) in found.items() if package.startswith("library/")]
    return [compiler, "build", "--unproved", "--target", "aarch64-macos", "--threads", str(threads),
            "--library-crates", ",".join(library), "--crate-name", name,
            *options(found[name][2], level),
            "--output", output, *roots]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    """One digest of every source file in the crates."""
    total = hashlib.sha256()
    for package, _, _ in crates().values():
        for path in sorted((ROOT / package / "src").rglob("*.r[st]")):
            total.update(f"{path.relative_to(ROOT).as_posix()} {digest(path)}\n".encode())
    return total.hexdigest()


def call(words):
    subprocess.run(words, check=True, stdin=subprocess.DEVNULL, timeout=3600)


def build(compiler, destination, threads, level="O3", call=call):
    """`call` runs the compiler, then the linker."""
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("use an Apple Silicon Mac")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output folder")
    if "," in str(ROOT):
        raise ValueError("the checkout's path cannot contain a comma")
    macho.layout(compiler, 2)
    before, found = sources(), crates()
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        image, made = work / "demo.s", work / "made"
        made.mkdir()
        call(command(compiler, image, threads, level))
        cross.check_image(image)
        call(["/bin/sh", cross.LINK, image, made / "demo"])
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", made / "demo"], check=True)
        macho.layout(made / "demo", 2)
        if sources() != before:
            raise ValueError("a source changed during the build")
        report = {"proved": False, "compiler_sha256": digest(compiler), "sources_sha256": before,
                  "options": options(found["demo"][2], level),
                  "crates": {name: deps for name, (_, deps, _) in found.items()},
                  "assembly_sha256": digest(image), "sha256": digest(made / "demo")}
        (made / "build.json").write_text(json.dumps(report, indent=2) + "\n")
        made.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("output", type=Path, help="new folder for the program")
    parser.add_argument("--threads", type=int, default=4, help="of the compiler (default: 4)")
    parser.add_argument("--level", choices=LEVELS, default="O3", help="of optimization (default: O3)")
    args = parser.parse_args()
    try:
        report = build(args.compiler.resolve(strict=True), args.output.absolute(), args.threads, args.level)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"native build: {error}\n")
    print(f"PASS {len(report['crates'])} crates with {' '.join(report['options']) or 'the options of a dev build'}")


if __name__ == "__main__":
    main()
