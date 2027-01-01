#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check or time a shared prime sieve on Apple Silicon. Downloads require --fetch-blood."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isqrt
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
SOURCE_FILES = ("src/main.rt", "src/sieve.rs", "blood/main.blood", "blood/package.blood")
BLOOD = "0.0.25"
BLOOD_URL = (f"https://github.com/anomalyco/blood/releases/download/v{BLOOD}/"
             f"blood-{BLOOD}-macos-arm64.tar.gz")
BLOOD_SHA = "d480f13c805a11a829297fd5dcc9cb0cef71fbcbbacae87725dd3edaabdbe566"


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(origin, dest):
    """Both compilers must see the same sieve, even if the checkout changes."""
    dest.mkdir()
    manifest = {}
    for name in SOURCE_FILES:
        data = (origin / name).read_bytes()
        manifest[name] = sha256(data).hexdigest()
        target = dest / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
    return manifest


def verify_snapshot(folder, manifest):
    actual = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
              if p.is_file()}
    if actual != manifest:
        raise ValueError("benchmark source snapshot changed")


def expected(n):
    """Odd-only reference, including 2 explicitly. Compute outside timed runs."""
    size = (n + 1) // 2
    odd = bytearray([1]) * size
    odd[0] = 0
    for p in range(3, isqrt(n) + 1, 2):
        if odd[p // 2]:
            start = p * p // 2
            odd[start::p] = bytes(len(range(start, size, p)))
    count = 1 + odd.count(1)
    total = 2 + sum(2 * i + 1 for i, prime in enumerate(odd) if prime)
    return f"{count} {total}\n".encode()


def tool(*command):
    return subprocess.check_output(command, timeout=30, text=True, stdin=subprocess.DEVNULL).strip()


def build_blood(args, work, baseline, source, extra=()):
    """Keep the pinned compiler, std-store, source and caches in the private job."""
    archive = work / "blood.tar.gz"
    if args.fetch_blood:
        subprocess.run(["/usr/bin/curl", "--disable", "--fail", "--location",
                        "--proto", "=https", "--proto-redir", "=https", "--retry", "2",
                        "--max-time", "180", "--output", archive, BLOOD_URL],
                       check=True, timeout=600)
    else:
        shutil.copyfile(args.blood_archive, archive)
    if digest(archive) != BLOOD_SHA:
        raise ValueError(f"Blood {BLOOD} archive SHA-256 mismatch")
    toolchain = work / "toolchain"
    toolchain.mkdir()
    subprocess.run(["/usr/bin/tar", "-xzf", archive, "-C", toolchain], check=True, timeout=180)
    compiler = toolchain / "blood"
    if not (toolchain / "std-store/sysroot.k2").is_file() or compiler.is_symlink():
        raise ValueError("incomplete Blood toolchain")
    project = work / "sieve"
    shutil.copytree(source, project)
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_")}
    env.update(BLOOD_TOOLCHAIN="local", BLOOD_CACHE_DIR=str(work / "cache"),
               HOME=str(work), TMPDIR=str(work))
    version = subprocess.check_output([compiler, "--version"], env=env, cwd=project,
                                      timeout=30, text=True).strip()
    if BLOOD not in version:
        raise ValueError(f"unexpected Blood version {version}")
    output = work / "blood"
    flags = ["build", "--dev" if baseline else "--release", *extra]
    subprocess.run([compiler, *flags, "-o", output], check=True, env=env, cwd=project,
                   stdin=subprocess.DEVNULL, timeout=600)
    return output, {"compiler": version, "flags": flags, "archive_sha256": BLOOD_SHA,
                    "archive": BLOOD_URL, "compiler_sha256": digest(compiler)}


def build(args, work, sources):
    native = args.native is not None
    baseline = native or args.baseline
    rustc = shutil.which("rustc")
    if not rustc:
        raise ValueError("rustc not found")
    flags = ["--edition=2024", "-C", "panic=abort", "-C", "overflow-checks=yes",
             "-C", "opt-level=0" if baseline else "opt-level=3"]
    rust = work / "rust"
    subprocess.run([rustc, *flags, sources / "src/sieve.rs", "-o", rust],
                   check=True, timeout=180, stdin=subprocess.DEVNULL)
    programs = {"rust": rust}
    info = {"rust": {"compiler": tool(rustc, "-Vv"), "flags": flags}}
    if args.image or native:
        rattle = work / "rattle"
        if native:
            prefix = args.native.resolve(strict=True)
            command = [HERE.parent / "bootstrap/build.py", prefix]
            compiler = {"bootstrap_sha256": digest(prefix / "bin/rattle-bootstrap"),
                        "library": {p.name: digest(p) for p in sorted((prefix / "lib").iterdir())
                                    if p.is_file()}}
        else:
            image = tool("docker", "image", "inspect", "--format", "{{.Id}}", args.image)
            if not image.startswith("sha256:"):
                raise ValueError("expected a local Docker image ID")
            command = [HERE.parent / "cross.py", "--image", image, "--compiler", args.compiler,
                       "--baseline" if baseline else "-O3"]
            compiler = {"image": image, "compiler": args.compiler}
        subprocess.run([sys.executable, "-B", *command, sources / "src/main.rt", "-o", rattle],
                       check=True, timeout=1800, stdin=subprocess.DEVNULL)
        programs["rattle"] = rattle
        info["rattle"] = dict(compiler, flags=["--baseline" if baseline else "-O3",
                                               "--target", "aarch64-macos", "--unproved"])
    if args.fetch_blood or args.blood_archive:
        programs["blood"], info["blood"] = build_blood(args, work, baseline, sources / "blood")
    for name, program in programs.items():
        if tool("xcrun", "lipo", "-archs", program) != "arm64":
            raise ValueError(f"{name} did not produce a thin arm64 executable")
        info[name].update(sha256=digest(program), bytes=program.stat().st_size)
    return programs, info


def trial(program, n, answer):
    start = time.perf_counter_ns()
    run = subprocess.run([program, str(n)], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    duration = time.perf_counter_ns() - start
    if run.returncode or run.stderr or run.stdout != answer:
        raise ValueError(f"{program.name} failed at n={n}, exit {run.returncode}, "
                         f"stdout {run.stdout[:100]!r}, stderr {run.stderr[:200]!r}, expected {answer!r}")
    return duration


def measure(programs, n, cycles):
    cases = {i: expected(i) for i in (2, 3, 4, 9, 49, 997, 1000, n)}
    labels = list(programs)
    for size, answer in cases.items():
        for program in programs.values():
            trial(program, size, answer)
    # A full rotation puts each language in every position once.
    runs = []
    for i in range(cycles * len(labels)):
        order = labels[i % len(labels):] + labels[:i % len(labels)]
        runs.append([{"program": name, "ns": trial(programs[name], n, cases[n])}
                     for name in order])
    summary = {}
    for name in labels:
        samples = [r["ns"] for group in runs for r in group if r["program"] == name]
        mid = median(samples)
        summary[name] = {"median_ns": mid, "mad_ns": median(abs(s - mid) for s in samples)}
    return {"limit": n, "checked": list(cases), "expected": cases[n].decode().strip(),
            "clock": "perf_counter_ns, wall time including startup and output",
            "rounds": runs, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--rust-only", action="store_true", help="control only, no comparison")
    mode.add_argument("--rust-blood", action="store_true", help="two controls without Rattle")
    blood = parser.add_mutually_exclusive_group()
    blood.add_argument("--blood-archive", type=Path, help="pinned local Mac ARM64 archive")
    blood.add_argument("--fetch-blood", action="store_true", help=f"download verified Blood {BLOOD}")
    mode.add_argument("--native", type=Path, help="first-party Mac bootstrap prefix, baseline only")
    mode.add_argument("--image", help="local ARM64 Linux Rattle compiler image, -O3 by default")
    parser.add_argument("--compiler", help="path inside --image (default rattle)")
    parser.add_argument("--baseline", action="store_true", help="baseline Rattle and rustc opt-level=0")
    parser.add_argument("--limit", type=int, default=4000000)
    parser.add_argument("--cycles", type=int, default=7, help="full rotations of execution order")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new report file")
    args = parser.parse_args()
    if not (2 <= args.limit <= 50000000 and 3 <= args.cycles <= 100):
        parser.error("limit must be 2..50000000 and cycles 3..100")
    with_blood = args.blood_archive or args.fetch_blood
    if args.rust_blood and not with_blood:
        parser.error("--rust-blood requires --blood-archive or --fetch-blood")
    if args.rust_only and with_blood:
        parser.error("--rust-only cannot be combined with a Blood compiler")
    if args.compiler and not args.image:
        parser.error("--compiler requires --image")
    if args.image is not None and (not args.image or args.image.startswith("-")):
        parser.error("invalid image name")
    args.compiler = args.compiler or "rattle"
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("use an Apple Silicon Mac with native arm64 Python")
    if args.output.exists() or args.output.is_symlink():
        parser.error("choose a new report filename")
    try:
        try:
            chip = subprocess.check_output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                                           timeout=10, text=True, stderr=subprocess.DEVNULL).strip()
        except subprocess.CalledProcessError:
            chip = "unavailable"
        with tempfile.TemporaryDirectory(prefix="rattle bench ") as tmp:
            work = Path(tmp).resolve()
            sources = work / "inputs"
            manifest = snapshot(HERE, sources)
            programs, info = build(args, work, sources)
            verify_snapshot(sources, manifest)
            data = measure(programs, args.limit, args.cycles)
            verify_snapshot(sources, manifest)
            scope = "Rust control only" if args.rust_only else "Rust and Rattle"
            if with_blood:
                scope = "Rust and Blood controls" if args.rust_blood else "Rust, Rattle and Blood"
            data.update(scope=scope,
                        utc=datetime.now(timezone.utc).isoformat(), chip=chip,
                        os=tool("sw_vers", "-productVersion"), arch=platform.machine(),
                        source=manifest, programs=info)
            with tempfile.TemporaryDirectory(dir=args.output.parent) as stage:
                dest = Path(stage) / "report.json"
                dest.write_text(json.dumps(data, indent=2) + "\n")
                os.link(dest, args.output)
        print(data["scope"], "verified", data["expected"], "report", args.output)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"bench: {error}\n")


if __name__ == "__main__":
    main()
