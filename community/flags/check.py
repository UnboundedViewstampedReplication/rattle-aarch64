# SPDX-License-Identifier: Apache-2.0
"""Assemble each instruction separately. No linking, execution or target SDK."""
import argparse
import os
import subprocess

CASES = (
    ("adds x0, x0, x1", None),
    ("cas x0, x1, [x2]", "lse"),
    ("cfinv", "flagm"),
    ("rmif x0, #0, #2", "flagm"),
    ("axflag", "altnzcv"),
)


def assemble(clang, target, instruction, feature):
    cmd = [clang, "--target=aarch64-linux-gnu", target,
           "-x", "assembler", "-c", "-o", os.devnull, "-"]
    result = subprocess.run(cmd, input=instruction + "\n", text=True, capture_output=True)
    if result.returncode == 0:
        return "yes"
    errors = [line for line in result.stderr.splitlines() if "error:" in line]
    if (result.returncode == 1 and feature and len(errors) == 1
            and errors[0].endswith("instruction requires: " + feature)):
        return "no"
    raise SystemExit(f"{target} {instruction}\n{result.stderr}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("cpu", nargs="*", help="additional Clang CPU names")
    args = parser.parse_args()
    targets = {
        "-march=armv8-a": "yes no no no no",
        "-march=armv8-a+flagm": "yes no yes yes no",
        "-march=armv8.5-a": "yes yes yes yes yes",
    }
    targets.update(("-mcpu=" + cpu, None) for cpu in args.cpu)
    print("target", *(asm.split()[0] for asm, _ in CASES))
    for target, expected in targets.items():
        row = " ".join(assemble(args.clang, target, *case) for case in CASES)
        print(target, row)
        if expected and row != expected:
            raise SystemExit(f"{target} expected {expected}")


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        raise SystemExit(str(error))
