#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a relocatable hosted compiler and AnTT checker from a trusted native generation.

python3 -IB macos/package/dev/host/compile.py PREFIX --generation GENERATION \
    --receipt-sha256 TRUSTED_SHA256_OF_GENERATION_JSON --vendor LOCKED_CARGO_VENDOR
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def required(ok, reason):
    if not ok:
        raise ValueError(reason)


def insert(file, needle, replacement):
    text = file.read_text(encoding="utf-8")
    required(text.count(needle) == 1, f"unexpected source in {file}")
    file.write_text(text.replace(needle, replacement), encoding="utf-8")


def adapt(repo, source):
    source.mkdir()
    (source / "rattle").symlink_to(repo / "rattle", target_is_directory=True)
    shutil.copytree(repo / "antt", source / "antt", ignore=shutil.ignore_patterns(
        ".git", "target", "vendor"))
    crates = source / "antt/crates"
    artifact = crates / "antt-elab/src/artifact.rs"
    needle = "fn linker_build_id() -> Result<String, String> {"
    insert(artifact, needle,
           '#[cfg(not(all(target_os = "macos", target_arch = "aarch64")))]\n' + needle)
    for path, addition in ((crates / "antt-process-sys/src/lib.rs", "process.rs"),
                           (artifact, "identity.rs")):
        with path.open("a", encoding="utf-8") as file:
            file.write("\n" + (HERE / addition).read_text(encoding="utf-8"))
    insert(crates / "antt-elab/Cargo.toml", "[dependencies]\n",
           '[dependencies]\nantt-process-sys = { path = "../antt-process-sys" }\n')


def environment(work, vendor, source):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CARGO_", "RUSTC", "RUSTFLAGS", "RUSTDOC"))}
    remap = ((vendor, "vendor"), (work, "rattle-host"), (source, "rattle"))
    # The Rust objects support 13.0. The final compiler and SDK target 26.0.
    env.update(CARGO_HOME=str(work / "cargo-home"), CARGO_NET_OFFLINE="true",
               MACOSX_DEPLOYMENT_TARGET="13.0", TMPDIR=str(work),
               CARGO_ENCODED_RUSTFLAGS=chr(31).join(
                   f"--remap-path-prefix={src}={dest}" for src, dest in remap))
    for name in ("rustc", "rustdoc", "cargo"):
        path = shutil.which(name)
        required(path, f"missing {name}")
        exe = Path(path).absolute()
        version = subprocess.check_output([exe, "--version"], env=env, cwd=work, text=True)
        required(version.startswith(name + " 1.100.1 "), f"use 1.100.1, got {version.strip()}")
        env[name.upper()] = str(exe)
    return env


def bridge(native, source, shims, vendor, work):
    cargo = work / "fresh-cargo"
    cargo.mkdir()
    native.cargo_setup(source, shims, cargo)
    # Stable Rust uses explicit source remapping instead of nightly trim-paths.
    insert(cargo / "Cargo.toml", 'cargo-features = ["trim-paths"]\n', "")
    insert(cargo / "Cargo.toml", 'trim-paths = "all"\n', "")
    env = environment(work, vendor, source)
    command = [env["CARGO"], "--config", 'source.crates-io.replace-with="vendored-sources"',
               "--config", "source.vendored-sources.directory=" + json.dumps(str(vendor))]
    subprocess.run([*command, "metadata", "--offline", "--format-version", "1"],
                   cwd=cargo, check=True, stdout=subprocess.DEVNULL, env=env)
    required(native.registry(cargo / "Cargo.lock") <= native.registry(source / "antt/Cargo.lock"),
             "Cargo resolved a dependency outside the pinned lock")
    subprocess.run([*command, "build", "--frozen", "--release", "--target-dir", work / "target",
                    "--target", "aarch64-apple-darwin", "-j", "4", "-p", "rattle-host"],
                   cwd=cargo, check=True, env=env)
    return work / "target/aarch64-apple-darwin/release/librattle_host.a"


def check_paths(path, work, repo, vendor):
    binary = path.read_bytes()
    markers = [b"/Users/", b"/private/tmp/", b"/tmp/", b"/private/var/", b"/var/folders/"]
    required(not any(p in binary for p in markers + [os.fsencode(f) for f in (work, repo, vendor)]),
             f"local path in {path.name}")


def build_emitter(chain, generation, report, repo, host):
    """Reuse the pinned CLI's interfaces and baseline objects, without the prover."""
    compiler, objects = generation / "rattle", generation / "objects"
    deps = ("core", "std", "cli", "backend", "codegen", "encoding", "limits", "pool")
    units = chain.capture.closure(report["units"], deps)
    shared = sorted(objects / (unit["name"] + ".object") for unit in units)
    target = host / "rattle-emit"
    with tempfile.TemporaryDirectory(dir=host) as tmp:
        work = Path(tmp).resolve()
        show = chain.native.show
        extra = show.compile_one(compiler, objects, "emit", HERE / "emit.rt", deps, work)
        binary = show.link(compiler, [*shared, extra], "emit", work)
        chain.executable(binary, {chain.SYSTEM})
        required(chain.read(generation) == report, "generation changed during emitter build")
        os.link(binary, target)
    print(target.name, chain.checksum(target))
    build_checker(chain, generation, report, repo, host)


def build_checker(chain, generation, report, repo, host):
    """rattle-mac-check: the reader of the Mac file theorem, which rattle-native runs."""
    compiler, objects = generation / "rattle", generation / "objects"
    deps = ("core", "std", "macho_writer")
    units = chain.capture.closure(report["units"], deps)
    shared = sorted(objects / (unit["name"] + ".object") for unit in units)
    target = host / "rattle-mac-check"
    source = repo / "rattle/compiler/backend/aarch64/macos/writer/check/main.rt"
    with tempfile.TemporaryDirectory(dir=host) as tmp:
        work = Path(tmp).resolve()
        show = chain.native.show
        extra = show.compile_one(compiler, objects, "rattle_mac_check", source, deps, work)
        binary = show.link(compiler, [*shared, extra], "rattle_mac_check", work)
        chain.executable(binary, {chain.SYSTEM})
        required(chain.read(generation) == report, "generation changed during checker build")
        os.link(binary, target)
    print(target.name, chain.checksum(target))


def assemble(args):
    repo = args.repository.resolve(strict=True)
    generation = args.generation.resolve(strict=True)
    sys.path[:0] = [str(repo / "macos/hosted"), str(HERE.parent)]
    import driver_files
    import generations as chain
    receipt = generation / "generation.json"
    required(chain.checksum(receipt) == args.receipt_sha256, "generation receipt hash differs")
    report = chain.read(generation)
    os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0")
    prefix = args.prefix.absolute()
    host = prefix / "share/rattle/host"
    host.mkdir(parents=True, exist_ok=False)
    if not args.emitter_only:
        build_host(args, chain, repo, generation, report, prefix)
    build_emitter(chain, generation, report, repo, host)
    driver_files.stage(repo, host)


def build_host(args, chain, repo, generation, report, prefix):
    vendor = args.vendor.resolve(strict=True)
    receipt = generation / "generation.json"
    out = prefix / "bin"
    out.mkdir(exist_ok=True, parents=True)
    for name in ("rattle-host", "antt-core"):
        required(not os.path.lexists(out / name), f"{name} already installed")
    with tempfile.TemporaryDirectory(dir=prefix) as tmp:
        work = Path(tmp).resolve()
        source, root, run = work / "source", work / "stage", work / "link"
        root.mkdir()
        run.mkdir()
        adapt(repo, source)
        # Reuse the standalone kernel's positive and negative checks.
        env = environment(work, vendor, repo)
        checker = root / "antt-core"
        subprocess.run([sys.executable, "-IB", repo / "macos/proofs/install.py", checker,
                        "--root", repo, "--vendor", vendor], check=True, env=env, cwd=work)
        shutil.copytree(generation / "objects", root / "objects")
        shims = root / "objects/antt.shims"
        lib = bridge(chain.native, source, shims, vendor, work)
        inputs = argparse.Namespace(library=lib, library_sha256=chain.checksum(lib),
                                    shims=shims, shims_sha256=chain.checksum(shims))
        # Relink the original objects, checking imports and guest ranges.
        proof = chain.link(inputs, root, run, generation / "rattle", repo / "rattle")
        for key in ("joined", "program.elf", "program.s"):
            required(proof["link"][key] == report["link"][key], f"changed {key}")
        required(proof["writer_source"] == report["writer_source"], "writer source mismatch")
        cli = root / "rattle"
        chain.executable(cli, chain.DEPENDENCIES)
        required(subprocess.check_output([cli, "--help"]) == (generation / "help").read_bytes(),
                 "CLI help changed")
        required(chain.read(generation) == report and chain.checksum(receipt) == args.receipt_sha256,
                 "generation changed during build")
        for binary in (cli, checker):
            check_paths(binary, work, repo, vendor)
        for binary, name in ((cli, "rattle-host"), (checker, "antt-core")):
            os.link(binary, out / name)
            print(name, chain.checksum(binary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--repository", type=Path, default=HERE.parents[3])
    parser.add_argument("--generation", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--vendor", type=Path)
    mode.add_argument("--emitter-only", action="store_true",
                      help="build only the proof driver and its native MIR emitter")
    parser.add_argument("--receipt-sha256", required=True)
    assemble(parser.parse_args())
