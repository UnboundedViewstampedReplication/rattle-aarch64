#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Start a new Mac compiler generation from a trusted native Rattle executable."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

import inputs
import native
from inputs import build, handoff

MAC = Path(__file__).resolve().parents[1]
REPO = MAC.parent
sys.path.insert(0, str(MAC / "optimizer"))
import capture
import mir_replay

GENERATED = ("build/compiler/backend/aarch64/tables/listings/src/lib.rt",
             "build/compiler/cli/source-hash/src/lib.rt",
             "build/compiler/proving/logic-hashes/src/lib.rt")


def verify_bundle(bundle, expected):
    if handoff.digest(bundle / "SHA256SUMS") != expected:
        raise ValueError("the generated source manifest does not match the pinned hash")
    manifest = ""
    for name in ("SOURCE", *GENERATED):
        file = bundle / name
        if file.resolve(strict=True) != file:
            raise ValueError("unexpected symlink in generated sources")
        manifest += f"{handoff.digest(file)}  {name}\n"
    if (bundle / "SHA256SUMS").read_bytes() != manifest.encode():
        raise ValueError("the generated sources differ from the manifest")
    revision = (bundle / "SOURCE").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("missing source revision")
    return revision


def materialize(bundle, target, refresh):
    tree = REPO / "rattle"
    full = capture.plan(tree)
    small = capture.plan(tree, "compiler/cli/bootstrap")
    labels = [u["label"] for u in full]
    inputs.validate(small, labels)
    capture.validate(full, small, labels)
    files = {}
    for unit in [*full, small[-1]]:
        root = bundle if unit["source"] in GENERATED else tree
        for p in inputs.files(root, (root / unit["source"]).parent, allow_links=True):
            path = p.relative_to(root)
            output = target / path
            output.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(p, output)
            files[str(path)] = handoff.digest(output)
    # Copy the graph too, for the optimizer capture's independent traversal.
    for p in [tree / "compiler/backend/aarch64/overlay", *tree.glob("compiler/**/BUILD.bazel"),
              *tree.glob("library/**/BUILD.bazel")]:
        dest = target / p.relative_to(tree)
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(p, dest)
    if capture.plan(target) != full or capture.plan(target, "compiler/cli/bootstrap") != small:
        raise ValueError("the materialized source graph differs from this checkout")
    identity = capture.compiler_id(full, files)
    source = target / GENERATED[1]
    expected = f'#![dialect(Rust)]\npub const HASH: &[u8] = b"{identity}";\n'
    if source.read_text() != expected:
        if not refresh:
            raise ValueError("different compiler ID, regenerate inputs or review source changes")
        source.write_text(expected)
    return small, labels, identity


def notices(root):
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(REPO / name, root / name)
    for project in ("rattle", "antt", "x86-model"):
        for p in (REPO / project).rglob("*"):
            dest = root / "notices" / p.relative_to(REPO)
            if ("build" not in p.relative_to(REPO).parts and p.is_file() and not p.is_symlink()
                    and p.name.upper().startswith(("LICENSE", "LICENCE", "UNLICENSE", "NOTICE", "COPYING",
                                                  "COPYRIGHT", "AUTHORS"))):
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(p, dest)


def transfer(prefix, image, dest, revision, records):
    """Record actual native provenance in the existing transfer format."""
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("use the full compiler source commit ID")
    handoff.check_hello(prefix / "hello")
    dest.mkdir()
    shutil.copyfile(image, dest / "bootstrap.s")
    shutil.copyfile(prefix / "hello.s", dest / "hello.s")
    shutil.copyfile(handoff.HELLO, dest / "hello.rt")
    shutil.copytree(prefix / "lib", dest / "lib")
    (dest / "SOURCE").write_text(revision + "\n")
    (dest / "inputs.txt").write_text("".join(f"{digest}  {name}\n" for name, digest in records.items()))
    (dest / "SHA256SUMS").write_text(handoff.checksums(dest))
    handoff.verify(dest)
    notices(dest)
    shutil.copyfile(dest / "SHA256SUMS", prefix / "handoff.sha256")


def bootstrap(seed, bundle, output, cli_hash, manifest_hash, *, legacy=False, refresh=False):
    build.require_mac()
    if os.path.lexists(output):
        raise ValueError("use a new destination")
    if handoff.digest(seed) != cli_hash:
        raise ValueError("wrong seed compiler")
    build.run("/usr/bin/codesign", "--verify", "--strict", seed)
    original = verify_bundle(bundle, manifest_hash)
    import subprocess
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain", "--", "rattle", "macos"], cwd=REPO):
        raise ValueError("use a clean checkout for compiler and runtime provenance")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        source = work / "sources"
        small, labels, identity = materialize(bundle, source, refresh)
        print(f"Generated inputs from {original}, compiler {identity} from {revision}", flush=True)
        records = {"initial-macos-cli": cli_hash, "generated-source-manifest": manifest_hash}
        writer = None
        if legacy:
            mir_replay.translator(work)
            writer = work / "translator"
            records["standalone-assembly-writer"] = handoff.digest(writer)
        first = work / "initial"
        native.stage(seed, source, small, first, legacy_writer=writer)
        result = work / "result"
        prefix, dest = result / "prefix", result / "handoff"
        (prefix / "bin").mkdir(parents=True)
        compiler = prefix / native.COMPILER
        shutil.copy2(first / native.COMPILER, compiler)
        records["rebuilt-macos-bootstrap"] = handoff.digest(compiler)
        # Rebuild all the library files with the new compiler ID. An older
        # seed's headers are incompatible even if the source is unchanged.
        library = [u for u in small if u["name"] in build.LIBS.split(",")]
        if len(library) != 7:
            raise ValueError("missing standard library dependencies")
        lib = prefix / "lib"
        lib.mkdir()
        for u in library:
            deps = [arg for dep in u["deps"] for arg in
                    ("--interface", lib / (dep + ".interface"),
                     "--codegen-interface", lib / (dep + ".codegen-interface"))]
            for kind in build.KINDS:
                name = u["name"]
                flags = ["--baseline"] if kind == "object" else []
                build.run(compiler, kind, "--library-crates", build.LIBS, "--crate-name", name,
                          "--output", lib / f"{name}.{kind}", *deps, *flags, u["source"], cwd=source)
        build.build(prefix, handoff.HELLO, prefix / "hello.s", emit_asm=True)
        build.link(prefix / "hello.s", prefix / "hello")
        transfer(prefix, first / "bootstrap.s", dest, revision, records)
        sha = handoff.digest(dest / "SHA256SUMS")
        inputs.capture(source, dest / "rebuild", sha, graph=(small, labels))
        capture.capture(dest, source)
        if handoff.digest(seed) != cli_hash or verify_bundle(bundle, manifest_hash) != original:
            raise ValueError("the seed or generated sources changed during the build")
        (result / "provenance.json").write_text(json.dumps({
            "seed": records, "generated_from": original, "compiler_commit": revision,
            "compiler_id": identity, "handoff_sha256": sha, "proved": False,
            "source_id_refresh_allowed": refresh}, sort_keys=True, indent=2) + "\n")
        result.rename(output)
    print(f"Native Mac bootstrap and matching handoff in {output}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("seed", type=Path)
    p.add_argument("bundle", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--cli-sha256", required=True)
    p.add_argument("--manifest-sha256", required=True)
    p.add_argument("--legacy-writer", action="store_true")
    p.add_argument("--refresh-source-id", action="store_true")
    args = p.parse_args()
    bootstrap(args.seed.resolve(strict=True), args.bundle.resolve(strict=True), args.output.absolute(),
              args.cli_sha256, args.manifest_sha256, legacy=args.legacy_writer, refresh=args.refresh_source_id)
