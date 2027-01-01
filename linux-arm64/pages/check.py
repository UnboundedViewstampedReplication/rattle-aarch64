#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py --rattle RATTLE --sources LIBRARY --out NEW_FOLDER [--native-only]

The same Rattle programs, the same files, under kernels with 4, 16 and 64 KiB pages: first on this
machine's own kernel, then in QEMU with pinned kernel packages, through link/tests/page_sizes.sh.
A control, a C program linked for 4 KiB pages only, has to fail on the larger pages. ARM64 Linux.
Needs gcc, and without --native-only qemu-system-aarch64, curl, cpio, xz and dpkg-deb.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TESTS = ROOT / "rattle/compiler/backend/aarch64/link/tests"
sys.path.insert(0, str(ROOT / "linux-arm64/static-cross"))
from build import LIBRARY  # noqa: E402

# Each program's root file and arguments.
PROGRAMS = {
    "hello": (ROOT / "linux-arm64/static-cross/hello.rt", ""),
    "mutex": (ROOT / "rattle/tests/programs/mutex/src/main.rs", ""),
    "stacks": (TESTS / "stacks.rt", ""),
    "remap": (TESTS / "remap.rt", ""),
    "deep": (ROOT / "rattle/tests/deep/src/main.rt", " /tmp 1000"),
}
LAUNCHPAD = "https://launchpad.net/ubuntu/+archive/primary/+files/"
SNAPSHOT = "https://snapshot.debian.org/archive/debian-security/20261228T000000Z/pool/updates/main/l/linux-signed-arm64/"
# page_sizes.sh's folder, URL, SHA-256.
PACKAGES = (
    ("k4", LAUNCHPAD + "linux-image-6.8.0-149-generic_6.8.0-149.149_arm64.deb",
     "d4b9a750643b7c9d5fdca5825155ed3ed0e4e9474705ad6a830fb90b397d5adb"),
    ("k16", SNAPSHOT + "linux-image-6.12.122%2Bdeb13-arm64-16k_6.12.122-1_arm64.deb",
     "05cbc713eb09f17de3b0e8dfadb5a7e309bbcd1aa5132b21d9e4c4ad2cedbf9d"),
    ("k64", LAUNCHPAD + "linux-image-6.8.0-149-generic-64k_6.8.0-149.149_arm64.deb",
     "e8e01d99b4f10cf644ee0413f08ffb9377e326188b8c3f43e314204099592ade"),
    ("busybox", LAUNCHPAD + "busybox-static_1.36.1-6ubuntu3.1_arm64.deb",
     "d96535e0402c011e0ee43449799df2f4504d44b842e4f2b3a6cbc845508eaafc"),
)
KERNELS = {"k4": 4096, "k16": 16384, "k64": 65536}
LIMITS = (8192, 1001, 512)
# A line that the kernel wrote to the console between a program's own.
KERNEL_MESSAGE = re.compile(r"\[ *\d+\.\d+\]")


def fail(message):
    print("FAIL:", message)
    sys.exit(1)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(rattle, sources, name, source, output):
    crates = [f"{n}={sources / n / 'src/lib.rt'}" + (f",{below}" if below else "") for n, below in LIBRARY]
    done = subprocess.run(
        [rattle, "build", "--target", "aarch64-linux", "--unproved", "--library-crates",
         ",".join(n for n, _ in LIBRARY), "--crate-name", name, "--output", output, *crates,
         f"{name}={source},core,std"], capture_output=True, text=True)
    if done.returncode:
        fail(f"building {name} ended with {done.returncode}\n{(done.stdout + done.stderr)[-2000:]}")


def misaligned(path, page):
    """Whether a loaded segment of the ELF file can't be mapped with pages of this size."""
    data = path.read_bytes()
    offset, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    for i in range(count):
        kind, _, in_file, at = struct.unpack_from("<IIQQ", data, offset + i * size)
        if kind == 1 and (at - in_file) % page:
            return True
    return False


def run_here(folder, programs):
    """What the programs do on this machine's kernel, in the words of page_sizes.sh's runs."""
    lines = []
    for limit in LIMITS:
        for program in programs:
            name, _, arguments = program.partition(" ")
            lines.append(f"RUN {Path(name).name} {arguments} stack={limit}")
            done = subprocess.run(
                ["sh", "-c", f'ulimit -s {limit} && exec ./{Path(name).name} {arguments}'], cwd=folder,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", timeout=600)
            lines += done.stdout.splitlines()
            lines.append(f"END {done.returncode if done.returncode >= 0 else 128 - done.returncode}")
    return lines


def runs(lines):
    """The runs of an output: (program, stack limit) -> status and what it printed."""
    found, at = {}, None
    for line in lines:
        if line.startswith("RUN "):
            at = (line.split()[1], line.rsplit("=", 1)[1])
            found[at] = dict(status=None, output=[])
        elif line.startswith("END ") and at:
            found[at]["status"], at = int(line.split()[1]), None
        elif at:
            found[at]["output"].append(line)
    return found


def fetch(work):
    for folder, url, wanted in PACKAGES:
        package = work / f"{folder}.deb"
        subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", package, url], check=True)
        if sha256(package) != wanted:
            fail(f"{url} has SHA-256 {sha256(package)}, not {wanted}: refused")
        subprocess.run(["dpkg-deb", "-x", package, work / folder], check=True)


def harness(work, programs):
    done = subprocess.run(["sh", TESTS / "page_sizes.sh", work, *programs], capture_output=True, text=True)
    print(done.stdout + done.stderr, end="", flush=True)
    found = {}
    for kernel, page in KERNELS.items():
        log = work / f"{kernel}.log"
        lines = log.read_text(errors="replace").splitlines() if log.is_file() else []
        if "DONE" not in lines:
            fail(f"{kernel} didn't finish\n" + "\n".join(lines[-30:]))
        if f"PAGE {page}" not in lines:
            fail(f"{kernel} didn't report pages of {page} bytes")
        found[kernel] = dict(
            release=next(l.split(" ", 1)[1] for l in lines if l.startswith("KERNEL ")), page=page,
            files={l.split()[2]: l.split()[1] for l in lines if l.startswith("HASH ")},
            runs=runs([l for l in lines if not KERNEL_MESSAGE.match(l)]))
    return done.returncode, found


def table(found):
    return [dict(program=p, stack_kib=int(s), status=r["status"], output="\n".join(r["output"]))
            for (p, s), r in found.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rattle", required=True, type=Path)
    parser.add_argument("--sources", required=True, type=Path, help="the library's sources")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--native-only", action="store_true")
    args = parser.parse_args()
    if platform.machine() != "aarch64" or platform.system() != "Linux":
        fail("this check needs ARM64 Linux")
    out = args.out.resolve()
    out.mkdir(parents=True)
    files = out / "files"
    files.mkdir()
    programs = []
    for name, (source, arguments) in PROGRAMS.items():
        build(args.rattle.resolve(), args.sources.resolve(), name, source, files / name)
        programs.append(f"{files / name}{arguments}")
    control = files / "control"
    subprocess.run(["gcc", "-static", "-O1", "-Wl,-z,max-page-size=4096,-z,common-page-size=4096,-Ttext-segment=0x401000",
                    "-o", control, HERE / "control.c"], check=True)
    if not (misaligned(control, 16384) and misaligned(control, 65536)) or misaligned(control, 4096):
        fail("the control's segments aren't aligned to 4 KiB only")
    for name in PROGRAMS:
        if misaligned(files / name, 65536):
            fail(f"{name} has a segment that 64 KiB pages can't map")

    cpu = sorted({l.split(":")[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                  if l.startswith("CPU part")})
    native = run_here(files, programs)
    record = dict(
        files={name: sha256(files / name) for name in (*PROGRAMS, "control")},
        native=dict(cpu="hardware" + " in a virtual machine" * (shutil.which("systemd-detect-virt") is not None
                    and subprocess.run(["systemd-detect-virt", "-q"]).returncode == 0),
                    cpu_part=cpu, release=platform.release(), page=os.sysconf("SC_PAGE_SIZE"),
                    runs=table(runs(native))))
    wanted = len(programs) * len(LIMITS)
    bad = [r for r in record["native"]["runs"] if r["status"] != 0]
    if bad or len(record["native"]["runs"]) != wanted:
        fail(f"on this machine's kernel: {bad[:3]}")
    if run_here(files, [str(control)]).count("loaded") != len(LIMITS):
        fail("the control doesn't run on this machine's kernel")
    print(f"native: {record['native']['page']}-byte pages, {wanted} runs exited with 0", flush=True)

    if not args.native_only:
        work = out / "qemu"
        work.mkdir()
        fetch(work)
        # The control gets the same kernels and nothing else of the first run.
        other = out / "qemu-control"
        other.mkdir()
        for folder, _, _ in PACKAGES:
            shutil.copytree(work / folder, other / folder, symlinks=True)
        status, found = harness(work, programs)
        record["packages"] = [dict(kernel=k, url=u, sha256=h) for k, u, h in PACKAGES]
        record["qemu"] = {k: dict(v, cpu="emulated", runs=table(v["runs"])) for k, v in found.items()}
        for kernel, each in record["qemu"].items():
            if each["files"] != {n: record["files"][n] for n in PROGRAMS}:
                fail(f"{kernel} ran other files")
            if each["runs"] != record["native"]["runs"]:
                fail(f"{kernel} printed or exited differently from this machine's kernel")
        if status:
            fail(f"page_sizes.sh ended with {status}")
        status, found = harness(other, [str(control)])
        record["control"] = {k: table(v["runs"]) for k, v in found.items()}
        (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
        small = record["control"]["k4"]
        if status != 1 or any(r["status"] or r["output"] != "loaded" for r in small):
            fail("the control didn't pass with 4 KiB pages and fail with larger ones")
        for kernel in ("k16", "k64"):
            if any(r["status"] == 0 or "loaded" in r["output"] for r in record["control"][kernel]):
                fail(f"the control ran under {kernel}")
            print(f"control refused by {kernel}: status {record['control'][kernel][0]['status']} "
                  f"{record['control'][kernel][0]['output']!r}")
    (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    print(f"PASS: {out / 'record.json'}" + " (native only)" * args.native_only)


if __name__ == "__main__":
    main()
