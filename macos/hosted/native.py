#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Experimental Darwin link for the unproved, hosted Rattle CLI."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

import layout

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "inspect"), str(MAC / "bootstrap"), str(MAC), str(MAC / "optimizer")]
import show
from capture import GRAPHS
from show import build, handoff, macho

RUNTIME = macho.RUNTIME
BASE = 0x104000000


def run(*args, **kwargs):
    return subprocess.run(args, timeout=kwargs.pop("timeout", 1800),
                          stdin=subprocess.DEVNULL, check=True, **kwargs)


def cargo_setup(repo, shims, work):
    # Compile the actual Rust facade as a dependency of the generated shims.
    # No Linux allocator, startup, libc or memory replacement is linked.
    image = (repo / "rattle/bootstrap/image/Cargo.toml").read_text()
    deps = image.split("[dependencies]\n")[1].split("[workspace]")[0]
    if 'path = "antt/crates/antt-elab"' not in deps:
        raise ValueError("unexpected facade manifest")
    lock = repo / "antt/Cargo.lock"
    shutil.copyfile(lock, work / "Cargo.lock")
    (work / "antt").symlink_to(repo / "antt", target_is_directory=True)
    (work / "facade").symlink_to(repo / "rattle/compiler/antt-facade", target_is_directory=True)
    (work / "Cargo.toml").write_text("""
cargo-features = ["trim-paths"]
[package]
name = "antt-facade"
edition = "2024"
[lib]
path = "facade/src/lib.rs"
[workspace]
members = ["host"]
exclude = ["antt"]
[profile.release]
trim-paths = "all"
overflow-checks = true
package.antt-appendvec.debug-assertions = true
[dependencies]
""" + deps)
    host = work / "host"
    host.mkdir()
    (host / "Cargo.toml").write_text("""
[package]
name = "rattle-host"
edition = "2024"
[lib]
path = "lib.rs"
crate-type = ["staticlib"]
[dependencies]
antt-facade = { path = ".." }
""")
    (host / "lib.rs").write_text('#[path = "antt.shims"]\nmod shims;\n')
    shutil.copyfile(shims, host / "antt.shims")


def registry(lock):
    import tomllib
    return {(dep["name"], dep["version"], dep["source"], dep["checksum"])
            for dep in tomllib.loads(lock.read_text())["package"] if "source" in dep}


def toolchain(repo):
    import tomllib
    pin = repo / "antt/rust-toolchain.toml"
    name = tomllib.loads(pin.read_text())["toolchain"]["channel"]
    if not re.fullmatch(r"nightly-[0-9]{4}-[0-9]{2}-[0-9]{2}", name):
        raise ValueError("AnTT requires a dated Rust nightly")
    return name


def archive(repo, shims, work):
    cargo_setup(repo, shims, work)
    # rustup run without --install fails if this exact toolchain is missing.
    # Do not let a compiler override select a different rustc. AnTT's build
    # fingerprint includes CARGO_ENCODED_RUSTFLAGS, so avoid per-build paths.
    pin = toolchain(repo)
    rust = ("rustup", "run", pin)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CARGO_BUILD_", "CARGO_PROFILE_", "CARGO_TARGET_", "RUSTC"))
           and k not in ("RUSTFLAGS", "RUSTUP_TOOLCHAIN", "CARGO_ENCODED_RUSTFLAGS", "RUSTDOC")}
    env.update(CARGO_NET_OFFLINE="true", CARGO_ENCODED_RUSTFLAGS="", RUSTUP_TOOLCHAIN=pin)
    versions = {name: run(*rust, name, "-Vv", cwd=work, stdout=subprocess.PIPE,
                          text=True, env=env).stdout.strip() for name in ("cargo", "rustc")}
    cargo = (*rust, "cargo")
    # Cargo adds the local facade and host to the copied lockfile. Check the
    # entire external set against the original before allowing compilation.
    run(*cargo, "metadata", "--offline", "--format-version", "1",
        cwd=work, stdout=subprocess.DEVNULL, env=env)
    if not registry(work / "Cargo.lock") <= registry(repo / "antt/Cargo.lock"):
        raise ValueError("dependencies differ from AnTT Cargo.lock")
    run(*cargo, "build", "--release", "--offline", "--locked", "--target-dir", work / "target",
        "--target", "aarch64-apple-darwin", "-p", "rattle-host", cwd=work, env=env)
    archive = work / "target/aarch64-apple-darwin/release/librattle_host.a"
    return archive, {"channel": pin, "versions": versions,
                     "lock_sha256": handoff.digest(repo / "antt/Cargo.lock"),
                     "resolved_lock_sha256": handoff.digest(work / "Cargo.lock")}


def link(work, assembly, imports, library, method, foreign=()):
    # The only change to the stock writer's output is the entry pointer.
    code, writable = macho.distances(assembly)
    text = assembly.read_text()
    if len(re.findall(r"^_rat_entry:\n\.quad _rat_image \+ [0-9]+$", text, re.M)) != 1:
        raise ValueError("unexpected entry pointer")
    guest = work / "guest.s"
    guest.write_text(re.sub(r"^\.quad _rat_image \+ [0-9]+$", ".quad _rat_host", text, flags=re.M))
    table = work / "table.s"
    table.write_text(imports)
    sdk = macho.sdk()
    obj = macho.assemble(guest, work, sdk)
    tab = work / "table.o"
    gate = work / "gate.o"
    shim = work / "shim.o"
    macho.compile_one(table, tab, sdk)
    macho.compile_one(RUNTIME / "gate.s", gate, sdk)
    clang = ["xcrun", "clang", "-arch", "arm64", "-isysroot", sdk, "-mmacosx-version-min=" + macho.minimum()]
    run(*clang, "-c", "-I", RUNTIME, "-O1", "-Wall", HERE / "hosted.c", "-o", shim)
    specs = [("__RIMPORT", "rx", 0), ("__RRO", "r", layout.PROGRAM),
             ("__RTEXT", "rx", layout.PROGRAM+code),
             ("__RDATA", "rw", layout.PROGRAM+code+writable)]
    out = work / "rattle"
    flags = []
    for name, prot, offset in specs:
        if method == "apple":
            flags += [f"-Wl,-segaddr,{name},{BASE+offset:#x}", f"-Wl,-segprot,{name},{prot},{prot}"]
        else:
            flags += ["-segprot", name, prot, prot]
    common = ["-o", out, shim, gate, tab, obj, *foreign, *([library] if library else []), "-liconv",
              "-framework", "Security", "-framework", "CoreFoundation"]
    # Rust archives can carry DWARF even for release builds. Omit the
    # linker debug map (absolute temporary paths) before signing, while
    # keeping ordinary symbols and the complete signed output comparison.
    if method == "apple":
        run(*clang, *flags, "-Wl,-S", "-Wl,-no_compact_unwind", "-Wl,-adhoc_codesign", *common)
    elif method == "lld":
        driver = macho.find_lld()
        flavor = ["-flavor", "darwin"] if Path(driver).name in ("rust-lld", "lld") else []
        version = json.loads((sdk / "SDKSettings.json").read_text())["Version"]
        rt = run("xcrun", "clang", "--print-resource-dir", stdout=subprocess.PIPE, text=True)
        runtime = Path(rt.stdout.strip()) / "lib/darwin/libclang_rt.osx.a"
        run(driver, *flavor, "-arch", "arm64", "-platform_version", "macos", macho.minimum(), version,
            "-syslibroot", sdk, "-lSystem", "-S", "-adhoc_codesign", *flags, *common, runtime)
    else:
        raise ValueError("unexpected linker")
    segments, sections = macho.layout(out, 2)
    base = segments["__RIMPORT"][0]
    for name, prot, offset in specs:
        start, size, rights = segments[name]
        if start != base + offset or rights != {"r": 1, "rx": 5, "rw": 3}[prot]:
            raise ValueError(f"{name} address or permissions differ")
        if name == "__RIMPORT" and (size != layout.PROGRAM
                or sections[(name, "__text")][:2] != (base, layout.PROGRAM)):
            raise ValueError("import table moved during link")
    run("/usr/bin/codesign", "--verify", "--strict", out)
    return out


def verify(prefix, objects):
    compiler, directory, linked = show.inputs(prefix)
    report = json.loads((objects / "optimizer.json").read_text())
    if report["inputs"]["bootstrap"] != handoff.digest(compiler):
        raise ValueError("the compiler differs from the one used for these objects")
    run("/usr/bin/codesign", "--verify", "--strict", compiler)
    full = objects / "full"
    names = sorted(full.glob("*.object"))
    if (full.is_symlink() or len(names) not in GRAPHS or not (full / "rattle.object").is_file()
            or not (full / "antt.object").is_file()):
        raise ValueError(f"expected the full CLI, found {len(names)} objects")
    expected = {p.with_suffix("." + kind).name for p in names for kind in build.KINDS}
    expected.update(("antt.shims", "rattle.imports"))
    if (expected != {p.name for p in full.iterdir()} or
            {n: handoff.digest(full / n) for n in expected} != report["full_objects"]):
        raise ValueError("unexpected or changed full CLI inputs")
    return compiler, directory, linked, names, report


def assemble(prefix, objects, dest, method):
    build.require_mac()
    if os.path.lexists(dest):
        raise ValueError("choose a new destination")
    state = verify(prefix, objects)
    compiler, directory, linked, names, report = state
    full = objects / "full"
    table, jumps = layout.imports((full / "rattle.imports").read_bytes())
    shims = full / "antt.shims"
    functions = layout.abi(shims.read_text())
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp).resolve()
        image, joined = work / "descriptor", work / "joined"
        image.write_bytes(layout.descriptor(table))
        run(compiler, "link", "--library-crates", build.LIBS, "--crate-name", "rattle",
            "--output", joined, "--unproved", "--image", image, *names, cwd=work)
        fixed, program = layout.unpack(joined.read_bytes(), table)
        assembly = work / "program.s"
        assembly.write_bytes(program)
        del program
        extra = show.compile_one(compiler, directory, "rewrite", HERE / "rewrite.rt",
                                 ("core", "std", "cli"), work)
        writer = show.link(compiler, [*linked, extra], "rewrite", work)
        run(writer, assembly, cwd=work)
        imports = layout.bridge(fixed, jumps, functions)
        library, rust = archive(MAC.parent, shims, work)
        cli = link(work, assembly, imports, library, method)
        help_text = run(cli, "--help", stdout=subprocess.PIPE, timeout=60).stdout
        if not all(word in help_text for word in (b"theorem ROOT", b"logic ", b"contracts ROOT")):
            raise ValueError("missing full CLI usage")
        # A usable compiler must also compile and execute a fresh program.
        build.compile_project(cli, full, MAC / "hello.rt", work, work / "hello.s")
        build.link(work / "hello.s", work / "hello")
        handoff.check_hello(work / "hello")
        if state != verify(prefix, objects):
            raise ValueError("hosted inputs changed during link")
        evidence = {"compiler_id": report["compiler_id"], "linker": method,
                    "bootstrap_sha256": report["inputs"]["bootstrap"], "rust": rust,
                    "library_sha256": handoff.digest(library),
                    "cli_sha256": handoff.digest(cli), "codesign_verified": True,
                    "help_sha256": hashlib.sha256(help_text).hexdigest(),
                    "hello_assembly_sha256": handoff.digest(work / "hello.s"),
                    "hello_mach_o_sha256": handoff.digest(work / "hello"),
                    "hello_ran": True}
        os.link(cli, dest)
    print("Signed full CLI launched, compiled and ran hello, SHA256", handoff.digest(dest))
    print("Compiler ID", report["compiler_id"], "No proof run or reproducibility claim.")
    return evidence


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rebuilt", type=Path)
    cli.add_argument("objects", type=Path)
    cli.add_argument("output", type=Path)
    method = "lld" if platform.mac_ver()[0].startswith("15.") else "apple"
    cli.add_argument("--linker", choices=("apple", "lld"), default=method)
    args = cli.parse_args()
    assemble(args.rebuilt.resolve(strict=True), args.objects.resolve(strict=True),
             args.output.absolute(), args.linker)
