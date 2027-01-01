#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the same Darwin programs unchecked and after a verdict, and compare their runs.

The unchecked build is the installed baseline compiler. The checked one is
`rattle-mac --prove` through the linker of this checkout, as native/proved.py
sets it up. The verdict is about the MIR under the ARM64 Linux model. Nothing
verifies Darwin.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "native"))
import proved

# Each program ends on its error path, with the status and output given here. The processes are two
# runs of one program joined by a pipe, first with a sender that sends and then with one that doesn't,
# and their result lists each sender's and receiver's status with the receiver's output.
AREAS = {
    "processes": ((0, 0, b"received: through a pipe\n"),
                  (0, 5, b"error path: the sender ended without sending\n")),
    "files": (5, b"read back: kept\nerror path: NotFound\n"),
    "threads": (5, b"sum 28, cleaned up 4\nerror path: Err(\"refused\"), cleaned up 5\n"),
    "sockets": (5, b"received: over loopback\nerror path: ConnectionRefused\n"),
}


def pipe(program, folder, send):
    sender = subprocess.Popen([program, send], cwd=folder, stdout=subprocess.PIPE,
                              stdin=subprocess.DEVNULL)
    with sender:
        receiver = subprocess.run([program, "receive"], cwd=folder, stdin=sender.stdout,
                                  capture_output=True, timeout=120)
    return sender.returncode, receiver.returncode, receiver.stdout


def run(program, folder):
    folder.mkdir()
    if program.name.startswith("processes"):
        return pipe(program, folder, "send"), pipe(program, folder, "quit")
    result = subprocess.run([program], cwd=folder, capture_output=True, timeout=120,
                            stdin=subprocess.DEVNULL)
    return result.returncode, result.stdout


def check(prefix, cache, expectations):
    failed = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        kit = proved.assemble(prefix, work)
        env = {"PATH": "", "RATTLE_PROOF_CACHE": str(cache or work / "cache")}
        for area, expected in expectations.items():
            source = HERE / f"{area}.rt"
            plain, checked = work / f"{area}-unchecked", work / f"{area}-checked"
            subprocess.run([prefix / "bin/rattle-baseline", source, "-o", plain], check=True,
                           capture_output=True, stdin=subprocess.DEVNULL)
            verdict = subprocess.run(
                [sys.executable, "-IB", kit / "share/rattle/host/build.py", source, "--prove",
                 "-o", checked], capture_output=True, stdin=subprocess.DEVNULL, env=env)
            unchecked = run(plain, work / f"{area}-run-unchecked")
            if unchecked != expected:
                failed.append(f"{area}: unchecked run gave {unchecked}")
            if verdict.returncode:
                failed.append(f"{area}: no verdict:\n{verdict.stderr.decode()[-3000:]}")
                print(f"{area}: unchecked {unchecked[0]}; NO VERDICT", flush=True)
                continue
            proven = run(checked, work / f"{area}-run-checked")
            if proven != unchecked:
                failed.append(f"{area}: checked run gave {proven}, unchecked {unchecked}")
            print(f"{area}: unchecked and checked gave {proven}, the same: "
                  f"{proven == unchecked}. Verified: MIR under the ARM64 Linux model. "
                  "Darwin: not verified.", flush=True)
    if failed:
        raise ValueError("\n".join(failed))
    print("PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    parser.add_argument("--control", action="store_true",
                        help="change one byte of an expected output; the comparison has to fail")
    args = parser.parse_args()
    try:
        expectations = dict(AREAS)
        if args.control:
            status, output = AREAS["files"]
            expectations = {"files": (status, output.replace(b"kept", b"Kept"))}
        check(args.prefix.resolve(), args.cache and args.cache.resolve(), expectations)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"compare: {error}\n")


if __name__ == "__main__":
    main()
