#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build Rattle crates, C sources, Rust files and Cargo packages from one manifest.

    manifest_build.py KIT project.toml -o OUTPUT [--level baseline|o3|o3-whole]

No theorem covers the program. Trusted code only: Cargo runs build scripts.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "hosted"), str(MAC / "bootstrap"), str(MAC / "optimizer"), str(MAC)]
sys.path.insert(0, str(HERE))
import build as bootstrap
import cross
import foreign
import layout
import mir_replay
import native
from show import macho

LIBS = bootstrap.LIBS.split(",")
O3 = ("-O3", "--no-fallback")
RUNTIME_EXPORTS = "the Darwin runtime imports this name, so an export would take its place"
RUNTIME_FOREIGN = "the Darwin runtime imports this name, so the C or Rust function takes its place"


def run(*args, **kwargs):
    result = subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=1800, **kwargs)
    if result.returncode:
        raise ValueError(f"{Path(str(args[0])).name} {args[1]} failed:\n{result.stderr[-4000:]}")
    return result.stdout


def manifest(path):
    """The parsed manifest, with every path made absolute and checked."""
    if path.suffix == ".crates":
        from crates import parse
        return parse(path)
    data = tomllib.loads(path.read_text())
    unknown = set(data) - {"crate", "c", "rust", "cargo"}
    if unknown or not data.get("crate"):
        raise ValueError(f"expected [[crate]] and optionally c, [rust], [cargo], not {sorted(unknown)}")
    base = path.parent

    def file(name):
        found = (base / name).resolve()
        if not found.exists():
            raise ValueError(f"missing {name}")
        return found

    crates, seen = [], set(cross.LIBRARY)
    for unit in data["crate"]:
        name, deps = unit["name"], list(unit.get("deps", []))
        if not re.fullmatch(r"[A-Za-z_]\w*", name) or name in seen or not seen.issuperset(deps):
            raise ValueError(f"crate {name!r}: duplicate name, or a dependency that isn't above it")
        seen.add(name)
        crates.append((name, file(unit["root"]), ["core", *[d for d in deps if d != "core"]]))
    rust = {name: (file(entry), "2024", []) for name, entry in data.get("rust", {}).items()}
    cargo = {name: {**entry, "path": file(entry["path"])} for name, entry in data.get("cargo", {}).items()}
    if set(rust) & set(cargo):
        raise ValueError("a Rust file and a Cargo dependency share a name")
    return crates, [(file(f), []) for f in data.get("c", [])], rust, cargo


def sources(root):
    """The Rattle files of a crate: its root's folder, without other crates' nested in it."""
    folder = root.parent
    return [p.read_text() for p in sorted(folder.rglob("*.rt"))] if folder.name == "src" \
        else [root.read_text()]


def objects(kit, level, crates, work):
    """An object of every crate, the library's included, and each crate's Rust shims."""
    compiler = kit / ("bin/rattle-bootstrap" if level == "baseline" else "bin/rattle-host")
    library = kit / ("lib" if level == "baseline" else "share/rattle/library")
    common = ("--library-crates", bootstrap.LIBS)
    built = {name: [] for name in LIBS}
    found, shims, result = {}, {}, []
    if level != "baseline":
        import mixed
        mixed.GRAPH.clear()
        mixed.GRAPH.update({n: list(d) for n, d in cross.LIBRARY.items()})
        mixed.GRAPH.update({n: d for n, _, d in crates})
        compiler_o3 = mixed.Compiler(compiler, work, threads=4)
        order = [(n, library / n / "src/lib.rt", list(d)) for n, d in cross.LIBRARY.items()] + crates
        for name, root, deps in order:
            compiler_o3.front(name, root, found, work)
    else:
        for name in LIBS:
            found[name] = library
        for name, root, deps in crates:
            for kind in bootstrap.KINDS:
                inputs = []
                for dep in deps:
                    inputs += ["--interface", found[dep] / (dep + ".interface"),
                               "--codegen-interface", found[dep] / (dep + ".codegen-interface")]
                extra = ["--baseline"] if kind == "object" else []
                run(compiler, kind, *common, "--crate-name", name, "--output", work / f"{name}.{kind}",
                    *extra, *inputs, root, cwd=root.parent)
            found[name] = work

    for name, root, deps in crates:
        if not any(re.search(r'\bextern\s+"Rust"', text) for text in sources(root)):
            continue
        inputs = []
        for dep in deps:
            inputs += ["--interface", found[dep] / (dep + ".interface")]
        out = work / (name + ".shims")
        run(compiler, "shims", *common, "--crate-name", name, "--output", out, *inputs, root,
            cwd=root.parent)
        shims[name] = out

    if level == "baseline":
        result = [library / (n + ".object") for n in LIBS] + [work / (n + ".object") for n, _, _ in crates]
    elif level == "o3":
        for name in [*cross.LIBRARY, *(n for n, _, _ in crates)]:
            result.append(compiler_o3.optimized(name, found, work / (name + ".o3")))
    else:
        top = crates[-1][0]
        result = [compiler_o3.run("object", top, work / "whole.o3", *mixed.O3, "--whole-program",
                                  *compiler_o3.bodies(top, found))]
    return compiler, result, shims


def rust_library(rust, cargo, shims, work):
    """One static library with the shims, the Rust files and the Cargo dependencies."""
    if not (rust or cargo or shims):
        return None
    top = work / "cargo"
    (top / "host").mkdir(parents=True)
    deps = []
    for name, (source, edition, requires) in rust.items():
        package = top / name
        package.mkdir()
        edges = []
        for dep in requires:
            target = cargo[dep]["path"] if dep in cargo else top / dep
            edges.append(f'{dep} = {{ path = {json.dumps(str(target))} }}')
        (package / "Cargo.toml").write_text(
            f'[package]\nname = "{name}"\nedition = "{edition}"\n[lib]\npath = {json.dumps(str(source))}\n'
            '[dependencies]\n' + "\n".join(edges) + "\n")
        deps.append(f'{name} = {{ path = {json.dumps(str(package))} }}')
    for name, entry in cargo.items():
        fields = [f'path = {json.dumps(str(entry["path"]))}']
        if "features" in entry:
            fields.append(f'features = {json.dumps(entry["features"])}')
        if "default-features" in entry:
            fields.append(f'default-features = {json.dumps(entry["default-features"])}')
        deps.append(f'{name} = {{ {", ".join(fields)} }}')
    (top / "host/Cargo.toml").write_text(
        '[package]\nname = "rattle-foreign"\nedition = "2024"\n[lib]\npath = "lib.rs"\n'
        'crate-type = ["staticlib"]\n[dependencies]\n' + "\n".join(deps) +
        '\n[profile.release]\noverflow-checks = true\n[workspace]\n')
    lines = []
    for name, path in shims.items():
        shutil.copyfile(path, top / "host" / (name + ".shims"))
        lines.append(f'#[path = "{name}.shims"]\nmod {name}_shims;\n')
    (top / "host/lib.rs").write_text("".join(lines))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RUSTFLAGS", "CARGO_BUILD_"))}
    env.update(CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(top / "target"),
               MACOSX_DEPLOYMENT_TARGET="26.0")
    run("cargo", "build", "--release", "--offline", "--manifest-path", top / "host/Cargo.toml",
        cwd=top, env=env)
    return top / "target/release/librattle_foreign.a"


def runtime_imports(work, sdk):
    """The names that the Darwin runtime takes from libSystem."""
    objects = []
    for source in (native.HERE / "hosted.c", native.RUNTIME / "gate.s"):
        objects.append(work / (source.name + ".o"))
        run("xcrun", "clang", "-c", "-arch", "arm64", "-isysroot", sdk, "-I", native.RUNTIME, "-O1",
            "-mmacosx-version-min=" + macho.minimum(), source, "-o", objects[-1])
    return {name.removeprefix("_") for name in macho.runtime_imports(objects)}


def link(kit, project, output, level="baseline"):
    bootstrap.require_mac()
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    os.environ["RATTLE_MACOS_MIN"] = "26.0"
    crates, c_sources, rust, cargo = manifest(project)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        compiler, compiled, shims = objects(kit, level, crates, work)
        common = ("--library-crates", bootstrap.LIBS, "--crate-name", crates[-1][0])
        run(compiler, "imports", *common, "--output", work / "rattle.imports", *compiled, cwd=work)
        body, imports, exports = foreign.table((work / "rattle.imports").read_bytes())

        texts = [t for _, root, _ in crates for t in sources(root)]
        declared, exporting = foreign.declarations(texts), foreign.exported(texts)
        shapes = {}
        for path in shims.values():
            shapes.update(foreign.shims(path.read_text()))
        targets, veneers = dict(imports), []
        for name in imports:
            if name in layout.LIBC:
                continue
            if name in foreign.VARIADIC:
                raise ValueError(f"{name}: a variadic function of libSystem can't be imported on a Mac")
            shape = shapes.get(name, declared.get(name))
            if shape is None:
                raise ValueError(f"{name}: no declaration found for this import")
            code = foreign.veneer(name, shape)
            if code:
                veneers += code
        for name in exports:
            if exporting.get(name, 0) > 8:
                raise ValueError(f"{name}: an export with more than eight parameters")

        sdk = macho.sdk()
        runtime = runtime_imports(work, sdk)
        taken = sorted(set(exports) & (runtime | {"main", "rat_host_spawn"}))
        if taken:
            raise ValueError(f"{', '.join(taken)}: {RUNTIME_EXPORTS}")

        (work / "descriptor").write_bytes(layout.descriptor(body))
        run(compiler, "link", *common, "--output", work / "joined", "--unproved", "--image",
            work / "descriptor", *compiled, cwd=work)
        fixed, program = foreign.joined((work / "joined").read_bytes(), body, exports)
        (work / "program.elf").write_bytes(program)
        mir_replay.translator(work)
        assembly = work / "program.s"
        run(work / "translator", work / "program.elf", assembly)

        table = layout.bridge(fixed, imports, None, exports)
        for name in imports:
            if f"_rat_abi_{name}:" in veneers:
                table = table.replace(f"_{name}@GOTPAGE", f"_rat_abi_{name}@GOTPAGE")
        table += "\n".join(veneers) + "\n"

        objects_c = []
        for index, (source, flags) in enumerate(c_sources):
            out = work / f"c{index}.o"
            run("xcrun", "clang", "-c", "-arch", "arm64", "-isysroot", sdk, "-mmacosx-version-min=26.0",
                "-O2", "-Wall", *flags, source, "-o", out, cwd=source.parent)
            objects_c.append(out)
        library = rust_library(rust, cargo, shims, work)
        method = "apple"
        program = native.link(work, assembly, table, library, method, objects_c)
        # C and Rust can define such a name too. The runtime's own are the ones that start with rat_.
        defined = {name.removeprefix("_") for made in (*objects_c, program)
                   for name in run("xcrun", "nm", "-gUj", made).split()}
        taken = sorted(name for name in runtime & defined if not name.startswith("rat_"))
        if taken:
            raise ValueError(f"{', '.join(taken)}: {RUNTIME_FOREIGN}")
        os.link(program, output)


def main():
    installed = MAC.parent.name == "rattle" and MAC.parent.parent.name == "share"
    parser = argparse.ArgumentParser(prog="rattle-mac manifest" if installed else None,
                                     description=__doc__.splitlines()[0])
    if installed:
        parser.set_defaults(kit=MAC.parents[2])
        parser.add_argument("--unproved", action="store_true", required=True,
                            help="acknowledge that this route checks no proof")
    else:
        parser.add_argument("kit", type=Path, help="an installed Rattle kit")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--level", choices=("baseline", "o3", "o3-whole"), default="baseline")
    args = parser.parse_args()
    try:
        link(args.kit.resolve(strict=True), args.manifest.resolve(strict=True), args.output.absolute(),
             args.level)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"manifest build: {error}\n")


if __name__ == "__main__":
    main()
