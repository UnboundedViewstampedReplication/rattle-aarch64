#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build Rattle crates, C sources, Rust files and Cargo packages from one manifest.

    manifest_build.py KIT project.toml -o OUTPUT [--level baseline|o3|o3-whole]

No theorem covers the program. Trusted code only: Cargo runs build scripts.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile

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


def dependency(name, entry):
    """Use the same feature request on every edge, including standalone Rust files."""
    fields = [f'path = {json.dumps(str(entry["path"]))}']
    if "version" in entry:
        version = entry["version"]
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version):
            raise ValueError(f"{name}: pin version as major.minor.patch")
        fields.append(f'version = "={version}"')
    for key in ("features", "default-features"):
        if key in entry:
            fields.append(f'{key} = {json.dumps(entry[key])}')
    return f'{name} = {{ {", ".join(fields)} }}'


def rust_library(rust, cargo, shims, work, cache=None):
    """Keep generated files and Cargo's lock outside user packages."""
    if not (rust or cargo or shims):
        return None
    for name in (*rust, *cargo):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name) or name in {"host", "target"}:
            raise ValueError(f"invalid or reserved Rust name {name!r}")
    top = cache or work / "cargo"
    top.mkdir(parents=True, exist_ok=True)
    with (top / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        library = build_cargo(rust, cargo, shims, top, cache is not None)
        if cache is None:
            return library
        # The next caller may replace Cargo's final archive as soon as we unlock.
        return shutil.copyfile(library, work / "librattle_foreign.a")


def build_cargo(rust, cargo, shims, top, report):
    def write(path, data):
        if not path.exists() or path.read_text() != data:
            path.write_text(data)

    (top / "host").mkdir(exist_ok=True)
    deps = []
    for name, (source, edition, requires) in rust.items():
        package = top / name
        package.mkdir(exist_ok=True)
        edges = []
        for dep in requires:
            edges.append(dependency(dep, cargo.get(dep, {"path": top / dep})))
        write(package / "Cargo.toml",
            f'[package]\nname = "{name}"\nedition = "{edition}"\n[lib]\npath = {json.dumps(str(source))}\n'
            '[dependencies]\n' + "\n".join(edges) + "\n")
        deps.append(f'{name} = {{ path = {json.dumps(str(package))} }}')
    deps.extend(dependency(name, entry) for name, entry in cargo.items())
    write(top / "host/Cargo.toml",
        '[package]\nname = "rattle-foreign"\nedition = "2024"\n[lib]\npath = "lib.rs"\n'
        'crate-type = ["staticlib"]\n[dependencies]\n' + "\n".join(deps) +
        '\n[profile.release]\noverflow-checks = true\n[workspace]\n')
    lines = []
    for name, path in shims.items():
        write(top / "host" / (name + ".shims"), path.read_text())
        lines.append(f'#[path = "{name}.shims"]\nmod {name}_shims;\n')
    write(top / "host/lib.rs", "".join(lines))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RUSTFLAGS", "CARGO_BUILD_"))}
    env.update(CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(top / "target"),
               MACOSX_DEPLOYMENT_TARGET="26.0")
    flags = ["--message-format=json-render-diagnostics"] if report else []
    output = run("cargo", "build", "--release", "--offline", *flags,
                 "--manifest-path", top / "host/Cargo.toml", cwd=top, env=env)
    if report:
        for line in output.splitlines():
            if line.startswith("{"):
                artifact = json.loads(line)
                if artifact.get("reason") == "compiler-artifact":
                    state = "reused" if artifact["fresh"] else "built"
                    print(f'cargo {state} {artifact["target"]["name"]}', file=sys.stderr)
    return top / "target/release/librattle_foreign.a"


def runtime_imports(work, sdk):
    """The names that the Darwin runtime takes from libSystem."""
    objects = []
    for source in (native.HERE / "hosted.c", native.RUNTIME / "gate.s"):
        objects.append(work / (source.name + ".o"))
        run("xcrun", "clang", "-c", "-arch", "arm64", "-isysroot", sdk, "-I", native.RUNTIME, "-O1",
            "-mmacosx-version-min=" + macho.minimum(), source, "-o", objects[-1])
    return {name.removeprefix("_") for name in macho.runtime_imports(objects)}


TRUST = ("Unproved build. Foreign implementations and generated shims are trusted, "
         "including their ABI, borrowing, ownership and drop behavior. "
         "No proof covers the Mac executable.")


def shim_archive(path, program, level, shims, shapes, imports, c_sources, rust, cargo):
    """Keep the exact Rust source handed to Cargo and record the trust boundary."""
    receipt = dict(proof="none", trust=TRUST, level=level,
                   executable_sha256=hashlib.sha256(program.read_bytes()).hexdigest(),
                   rust_files=sorted(rust), cargo_packages=sorted(cargo),
                   c_files=[source.name for source, _ in c_sources],
                   imports=sorted(imports), generated_symbols=sorted(shapes))
    with zipfile.ZipFile(path, "x") as archive:
        for name, source in shims.items():
            archive.writestr(name + ".rs", source.read_text())
        archive.writestr("trust.json", json.dumps(receipt, sort_keys=True, indent=2) + "\n")


def link(kit, project, output, level="baseline", cargo_cache=None, emit_shims=None):
    bootstrap.require_mac()
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    if emit_shims is not None and (emit_shims.exists() or emit_shims.is_symlink()
                                   or emit_shims.resolve() == output.resolve()):
        raise ValueError("choose a new, distinct shim archive")
    os.environ["RATTLE_MACOS_MIN"] = "26.0"
    crates, c_sources, rust, cargo = manifest(project)
    if c_sources or rust or cargo:
        print(TRUST, file=sys.stderr)
    if cargo_cache is not None:
        key = hashlib.sha256(os.fsencode(project)).hexdigest()
        cargo_cache = cargo_cache.resolve() / ("rattle-" + key)
        if any(cargo_cache.is_relative_to(entry["path"]) for entry in cargo.values()):
            raise ValueError("place the Cargo cache outside dependency packages")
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
        library = rust_library(rust, cargo, shims, work, cargo_cache)
        method = "apple"
        program = native.link(work, assembly, table, library, method, objects_c)
        # C and Rust can define such a name too. The runtime's own are the ones that start with rat_.
        defined = {name.removeprefix("_") for made in (*objects_c, program)
                   for name in run("xcrun", "nm", "-gUj", made).split()}
        taken = sorted(name for name in runtime & defined if not name.startswith("rat_"))
        if taken:
            raise ValueError(f"{', '.join(taken)}: {RUNTIME_FOREIGN}")
        if emit_shims is None:
            os.link(program, output)
            return
        with tempfile.TemporaryDirectory(dir=emit_shims.parent) as scratch:
            archive = Path(scratch) / "shims.zip"
            shim_archive(archive, program, level, shims, shapes, imports, c_sources, rust, cargo)
            os.link(archive, emit_shims)
            try:
                os.link(program, output)
            except OSError:
                if emit_shims.samefile(archive):
                    emit_shims.unlink()
                raise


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
    parser.add_argument("--cargo-cache", type=Path, help="reuse Cargo artifacts in this private directory")
    parser.add_argument("--emit-shims", type=Path, metavar="FILE.zip",
                        help="save generated Rust shims and the foreign trust boundary")
    args = parser.parse_args()
    try:
        link(args.kit.resolve(strict=True), args.manifest.resolve(strict=True), args.output.absolute(),
             args.level, args.cargo_cache, args.emit_shims)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"manifest build: {error}\n")


if __name__ == "__main__":
    main()
