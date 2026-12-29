#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the portable AArch64 source consistency checks without compiling Rattle."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "rattle/compiler/backend/aarch64"
RUNTIME = BACKEND / "runtime"


def run(directory, script, *args):
    return subprocess.check_output(
        [sys.executable, "-IB", script, *args], cwd=directory
    )


def check_encodings(linker):
    """Assemble the recorded examples independently and resolve page relocations."""
    samples = BACKEND / "model/tests/vectors/sample"
    cases = [line.split("\t") for path in sorted(samples.glob("*.tsv"))
             for line in path.read_text().splitlines() if line and not line.startswith("#")]
    if not cases:
        sys.exit("No hardware samples found")
    asm = ".arch armv8.1-a\n.text\n" + "".join(row[3] + "\n" for row in cases)
    with TemporaryDirectory() as work:
        subprocess.run(["clang", "--target=aarch64-linux-gnu", "-c", "-x", "assembler",
                        "-o", "samples.o", "-"], cwd=work, input=asm.encode(), check=True)
        driver = [linker, "-flavor", "gnu"] if Path(linker).name == "rust-lld" else [linker]
        subprocess.run(driver + ["-Ttext=0x400000", "-e", "0", "samples.o", "-o", "samples.elf"],
                       cwd=work, check=True)
        subprocess.run(["llvm-objcopy", "-O", "binary", "--only-section=.text",
                        "samples.elf", "samples.bin"], cwd=work, check=True)
        data = (Path(work) / "samples.bin").read_bytes()
    if len(data) != 4 * len(cases):
        sys.exit("Expected one 32-bit instruction per sample")
    for i, row in enumerate(cases):
        word = int.from_bytes(data[4*i:4*i+4], "little")
        if word != int(row[4], 16):
            sys.exit(f"{row[0]} {row[3]}: LLVM gave {word:08x}, recorded {row[4]}")
    print(f"{len(cases)} recorded instruction words match LLVM after linking")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm", action="store_true", help="compare sample words using LLVM")
    parser.add_argument("--linker", default="ld.lld", help="ld.lld or path to rust-lld")
    args = parser.parse_args()
    print(run(BACKEND, "proofs/addresses.py", "--check").decode().strip())

    rows = run(RUNTIME, "tests/rows.py")
    if rows != (RUNTIME / "specs/Calls.antt").read_bytes():
        sys.exit("runtime/specs/Calls.antt differs from the table in runtime/src/calls.rt")
    count = sum(line.startswith(b'  ("') for line in rows.splitlines())
    if not count:
        sys.exit("No system calls found")
    print(f"{count} system call entries match the generated specification")

    # The Mac build stops at a compiler graph that macos/optimizer/capture.py doesn't list.
    subprocess.run([sys.executable, "-B", "macos/optimizer/test_optimizer.py", "-q",
                    "Optimizer.test_graph"], cwd=ROOT, check=True)
    print(run(ROOT / "arm64-evidence/syscalls", "check.py").decode().strip())

    # The packages of the small backend's proofs are generated; a change of their sources has to be taken over.
    packages = subprocess.run([sys.executable, "-IB", "rattle/bootstrap/aarch64/mini/packages.py", "--check"],
                              cwd=ROOT, capture_output=True, text=True)
    if packages.returncode:
        sys.exit(f"rattle/bootstrap/aarch64/mini/packages.py --check:\n{(packages.stdout or packages.stderr).strip()}")
    print("The generated packages of the mini proofs match their sources")

    # Each recorded run names the hashes of what it checked. A later change of a source has to be run again.
    for record in ("wc/status.py", "wc/cases/cases.py", "ow/status.py", "ow/receipts.py"):
        done = subprocess.run([sys.executable, "-B", record], cwd=ROOT / "arm64-evidence",
                              capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"arm64-evidence/{record}: {(done.stderr or done.stdout).strip().splitlines()[-1]}")
    print("The records of arm64-evidence/wc and ow match their sources")

    # The linter can report differences with a zero exit status.
    report = run(RUNTIME, "tests/spec_lint.py").decode().splitlines()
    checks = sum(line.startswith("OK ") for line in report)
    if not checks or report[-1] != "ALL OK" or any(line.startswith("DIFF") for line in report):
        sys.exit("\n".join(report) or "No runtime comparisons ran")
    print(f"{checks} runtime instruction and constant comparisons passed")
    if args.llvm:
        check_encodings(args.linker)
    print("No Rattle compiler build, hardware run or proof checking ran.")


if __name__ == "__main__":
    main()
