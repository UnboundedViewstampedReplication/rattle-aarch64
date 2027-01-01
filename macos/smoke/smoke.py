#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run wcygan/rattle's 35 Darwin smoke probes through a hosted Mac compiler, and what they compute natively."""
import argparse
import contextlib
import json
from pathlib import Path
import platform
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "hosted"), str(MAC / "llvm"), str(MAC / "optimizer"), str(MAC)]
import compare
import cross
import macho
import mir_replay
import mixed
import registers
import validate
import writer
from mixed import require
from probes import COMMIT, INPUTS, PROBES

LEVELS = {"baseline": ("--baseline",), "dev": (), "o3": mixed.O3}
GRAPH = {**cross.LIBRARY, "app": ("core", "std")}
# `mov x18, x0`, for a control.
TAKES_X18 = 0xAA0003F2
KV_LOG = Path("/tmp/rattle_darwin_kv_demo.log")
KV_OUTPUT = (rb"darwin_kv: applied=6 keys=3 target=aarch64-apple-darwin backend=arm64_baseline "
             rb"status=verified-mac has_temp=false elapsed_us=\d+\n")


class Compiler(mixed.Compiler):
    """mixed.py's, for programs of one crate over the library."""

    def __init__(self, path, work, threads=2):
        super().__init__(path, work, threads)
        self.built, self.objects = {}, {}

    def interfaces(self, name, built):
        return [arg for dep in GRAPH[name] for arg in (
            "--interface", built[dep] / (dep + ".interface"),
            "--codegen-interface", built[dep] / (dep + ".rtc"))]

    def bodies(self, name, built, kind="bodies"):
        below = list(cross.LIBRARY) if name == "app" else mixed.below(name)
        return [built[name] / (name + ".bodies"), *(built[d] / f"{d}.{kind}" for d in below)]

    def library(self, sources, folder):
        """Each crate of the library, once for each level."""
        for name in cross.LIBRARY:
            print(f"Building {name}", flush=True)
            root = sources / name / "src/lib.rt"
            self.front(name, root, self.built, folder)
            for level in LEVELS:
                self.objects[name, level] = self.compiled(name, root, level, folder / f"{name}.{level}")

    def compiled(self, name, root, level, output):
        if level == "baseline":
            return self.baseline(name, root, self.built, output)
        # A dev build copies only what the crates below export, and O3 may copy anything.
        kind = "rtg" if level == "dev" else "bodies"
        return self.run("object", name, output, *LEVELS[level], *self.bodies(name, self.built, kind))

    def application(self, label, root, folder):
        """The program at each level: (level, its ELF, the signed Mac program)."""
        self.run("bodies", "app", folder / "app.bodies", *self.interfaces("app", self.built), root)
        self.built["app"] = folder
        for level in LEVELS:
            own = self.compiled("app", root, level, folder / f"app.{level}")
            name = f"{label}-{level}"
            program = self.link(name, [*(self.objects[n, level] for n in cross.LIBRARY), own])
            yield level, self.work / (name + ".elf"), program


def signature(program):
    """`codesign` has to accept the program's signature as it is on disk."""
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True, timeout=120)
    shown = subprocess.run(["/usr/bin/codesign", "--display", "--verbose=2", program], check=True,
                           capture_output=True, text=True, timeout=120).stderr
    return re.search(r"flags=\S+", shown)[0].removeprefix("flags=")


def text_section(elf):
    """The address, size and place in the file of the section with the functions and the tables between them."""
    with elf.open("rb") as f:
        header = f.read(64)
        table, = struct.unpack_from("<Q", header, 40)
        count, = struct.unpack_from("<H", header, 60)
        f.seek(table)
        data = f.read(64 * count)
    rows = [struct.unpack_from("<IIQQQQ", data, 64 * i) for i in range(count)]
    found = [(row[3], row[5], row[4]) for row in rows if row[1] == 1 and row[2] & 4]
    require(len(found) == 1, f"{elf.name} has {len(found)} sections with code")
    return found[0]


def rewritten(elf, program):
    """Count the system calls that became branches. With any other difference the ELF isn't this program's."""
    files = {}
    segments, _ = macho.layout(program, 2, file_ranges=files)
    start, size, at = text_section(elf)
    require(segments["__RTEXT"][0] == segments["__RRO"][0] + start, f"{program.name} has another layout")
    count = 0
    with elf.open("rb") as left, program.open("rb") as right:
        left.seek(at)
        right.seek(files["__RTEXT"][0])
        for place in range(0, size, 4096):
            length = min(4096, size - place)
            ours, theirs = left.read(length), right.read(length)
            require(len(ours) == len(theirs) == length, f"{program.name} is cut short")
            if ours != theirs:
                for (call,), (branch,) in zip(struct.iter_unpack("<I", ours), struct.iter_unpack("<I", theirs)):
                    if call != branch:
                        require(call & 0xFFE0001F == 0xD4000001 and branch >> 26 == 0b000101,
                                f"{program.name} differs from its ELF")
                        count += 1
    return count


def reserved(elf, program):
    """No instruction of the whole program may name X18: neither Rattle's functions nor the Mac runtime."""
    segments, _ = macho.layout(program, 2)
    anchor = segments["__RRO"][0]
    start, size, _ = text_section(elf)
    functions = [(anchor + address, length) for _, address, length in validate.symbols(elf)]
    found = registers.scan(program, functions, (anchor + start, size))
    require(not found["x18"], f"{program.name} names X18: {found['x18'][:4]}")
    return {key: len(value) if isinstance(value, list) else value for key, value in found.items()}


def inspect(rattle, elf, program):
    return {"signature": signature(program), "registers": reserved(elf, program),
            "system_calls": rewritten(elf, program), "mac_writer": rattle.writers[program.name],
            "elf_sha256": mir_replay.digest(elf), "mach_o_sha256": mir_replay.digest(program)}


def observe(program):
    """What it prints for each input."""
    seen = {}
    for n in INPUTS:
        result = compare.run(program.name, [program, str(n)], b"", 30)
        require(not result.status and not result.stderr, f"{program.name} failed at {n}: {result!r}")
        seen[str(n)] = result.stdout.decode("ascii")
    return seen


def silent(program):
    """A probe with a `main` of its own has nothing to print."""
    result = compare.run(program.name, [program], b"", 30)
    require(result == compare.Result(0, b"", b""), f"{program.name} gave {result!r}")
    return "exit 0, no output"


def rustc(text, output, kind="bin"):
    """Build the same text as Rust, or say that rustc refuses it."""
    source = output.with_suffix(".rs")
    source.write_text(text.replace("#[unconfined]\n", ""))
    result = subprocess.run(["rustc", "--edition=2024", "-Awarnings", "-Coverflow-checks=yes", "-Cpanic=abort",
                             "--crate-name=app", f"--crate-type={kind}", source, "-o", output],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    require(result.returncode in (0, 1), f"rustc exited {result.returncode}: {result.stderr[:4096]}")
    return not result.returncode


def matrix(rattle):
    """Every probe as the peer has it, then as a program that prints what it computes."""
    report = {}
    for probe in PROBES:
        folder = rattle.work / "probes" / probe.name
        folder.mkdir(parents=True)
        root = folder / "app.rt"
        root.write_text(probe.source + "\n")
        flags = rattle.interfaces("app", rattle.built)
        row = {"rustc_accepts": rustc(probe.source, folder / "peer", "bin" if probe.has_main else "lib")}
        if probe.refusal:
            for step, output, more in (("mir", "app.mir", ()), ("object", "app.object", ("--baseline",))):
                said = rattle.refuse(probe.refusal, step, "app", folder / output, *more, *flags, root)
            row["refused"] = said.replace(f"probes/{probe.name}/", "").splitlines()
        else:
            rattle.run("mir", "app", folder / "app.mir", *flags, root)
            row["accepted"] = True
            if probe.has_main:
                row["as_it_is"] = {level: {**inspect(rattle, elf, program), "result": silent(program)}
                                   for level, elf, program in rattle.application(probe.name + "-peer", root, folder)}

        root = folder / "shown.rt"
        root.write_text(probe.program())
        reference = folder / "reference"
        require(rustc(probe.program(), reference), f"rustc refuses the program of {probe.name}")
        row["output"] = expected = observe(reference)
        row["programs"] = {}
        for level, elf, program in rattle.application(probe.name, root, folder):
            require(observe(program) == expected, f"{program.name} disagrees with rustc")
            row["programs"][level] = inspect(rattle, elf, program)
        report[probe.name] = row
        print("PASS", probe.name, "refused, and repaired" if probe.refusal else "", flush=True)
        shutil.rmtree(folder)
        for path in rattle.work.glob(probe.name + "-*"):
            path.unlink()
    return report


def key_value(rattle):
    """The peer's program with the standard library, unchanged. It writes one log in /tmp."""
    require(not KV_LOG.exists() and not KV_LOG.is_symlink(), f"{KV_LOG} is already there")
    folder = rattle.work / "darwin_kv"
    folder.mkdir()
    root = folder / "main.rt"
    shutil.copyfile(HERE / "darwin_kv.rt", root)
    report = {"source_sha256": mir_replay.digest(root), "programs": {}}
    try:
        for level, elf, program in rattle.application("darwin_kv", root, folder):
            result = compare.run(program.name, [program], b"", 30)
            require(not result.status and not result.stderr and re.fullmatch(KV_OUTPUT, result.stdout),
                    f"{program.name} gave {result!r}")
            report["programs"][level] = {**inspect(rattle, elf, program), "output": result.stdout.decode()}
    finally:
        KV_LOG.unlink(missing_ok=True)
    print("PASS darwin_kv", flush=True)
    return report


def controls(rattle):
    """What the checks have to notice: one changed instruction, a missing signature, and real uses of X18."""
    folder = rattle.work / "controls"
    folder.mkdir()
    root = folder / "app.rt"
    root.write_text(next(p for p in PROBES if p.name == "v1").program())
    (_, elf, program), = [built for built in rattle.application("control", root, folder) if built[0] == "baseline"]
    report = {}

    # The first instruction of `main` becomes `mov x18, x0`.
    offset = validate.check(elf, program, ["app::main"])["app::main"]
    altered = rattle.work / "smoke-altered"
    data = bytearray(program.read_bytes())
    struct.pack_into("<I", data, offset, TAKES_X18)
    altered.write_bytes(data)
    altered.chmod(0o755)
    try:
        reserved(elf, altered)
        raise AssertionError("the scan missed an X18 in main")
    except ValueError as error:
        report["altered_scan"] = str(error)
    require("aa0003f2 mov x18, x0" in report["altered_scan"], report["altered_scan"])
    report["altered_run"] = killed(altered)
    # A new signature makes the file valid again, so only the scan can tell.
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", altered], check=True, capture_output=True)
    report["altered_signed_again"] = signature(altered)

    unsigned = rattle.work / "smoke-unsigned"
    shutil.copy(program, unsigned)
    subprocess.run(["/usr/bin/codesign", "--remove-signature", unsigned], check=True, capture_output=True)
    report["unsigned_run"] = killed(unsigned)

    uses = rattle.work / "smoke-x18"
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-march=armv8.1-a", HERE / "x18.s", "-o", uses], check=True)
    signature(uses)
    found = registers.scan(uses)["x18"]
    require(len(found) == (HERE / "x18.s").read_text().count("// uses\n"), f"the scan of x18.s found {found}")
    result = compare.run(uses.name, [uses], b"", 60)
    require(not result.status and re.fullmatch(rb"\d+ of 200\n", result.stdout), f"x18.s gave {result!r}")
    report.update(x18_uses_found=len(found), x18_lost_in_sleep=result.stdout.decode().strip())
    print("PASS controls", flush=True)
    return report


def killed(program):
    """`codesign` refuses the file, and macOS stops it before it can print."""
    result = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], capture_output=True, text=True)
    require(result.returncode == 1, f"codesign accepts {program.name}")
    said = result.stderr.strip().splitlines()[0].replace(f"{program}: ", "")
    result = compare.run(program.name, [program, "1"], b"", 30)
    require(result == compare.Result(-signal.SIGKILL, b"", b""), f"{program.name} gave {result!r}")
    return f"codesign: {said}. Killed by macOS (SIGKILL)"


def check(path, library, destination):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "use an Apple Silicon Mac")
    require(not destination.exists() and not destination.is_symlink(), "choose a new output file")
    path, library = path.resolve(strict=True), library.resolve(strict=True)
    identity = mir_replay.digest(path)
    report = {"scope": "unproved builds and a finite comparison with rustc", "proved": False, "peer_commit": COMMIT,
              "compiler": {"sha256": identity, "signature": signature(path)}, "macos": platform.mac_ver()[0]}
    for key, command in (("rustc", ["rustc", "-V"]), ("objdump", ["xcrun", "objdump", "--version"])):
        lines = subprocess.run(command, check=True, capture_output=True, text=True).stdout.splitlines()
        report[key] = next(line.strip() for line in lines if "version" in line or key in line)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        with contextlib.chdir(work):
            report["writer_source_sha256"] = writer.translator(mir_replay)
        rattle = Compiler(path, work)
        parts = work / "parts"
        parts.mkdir()
        rattle.library(library, parts)
        report["library_objects_sha256"] = {f"{name}.{level}": mir_replay.digest(output)
                                            for (name, level), output in rattle.objects.items()}
        report["controls"] = controls(rattle)
        report["probes"] = matrix(rattle)
        report["darwin_kv"] = key_value(rattle)
    require(identity == mir_replay.digest(path), "the compiler changed during the check")
    destination.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("--library", type=Path, required=True, help="the library sources of the same installation")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new JSON file for the results")
    args = parser.parse_args()
    try:
        report = check(args.compiler, args.library, args.output.absolute())
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"smoke: {error}\n")
    rows = report["probes"].values()
    programs = [p for row in (*rows, report["darwin_kv"]) for key in ("programs", "as_it_is")
                for p in row.get(key, {}).values()]
    print(f"PASS {len(rows)} probes, {sum('refused' in row for row in rows)} of them refused, and "
          f"{len(programs)} signed programs that ran and never name X18")


if __name__ == "__main__":
    main()
