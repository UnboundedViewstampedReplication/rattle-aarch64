#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a Boolean .rt contract, then emit and test a native LLVM executable."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import check
from translate import Parser


def lower(contract):
    # Expressions in this subset are pure and total, so both operands of
    # select, and and or can be evaluated without changing the result.
    code = []
    values = {"true": "true", "false": "false"}
    values.update({arg: f"%{arg}" for arg in contract.args})

    def emit(expr):
        if isinstance(expr, str):
            return values[expr]
        op, *children = expr
        operands = [emit(child) for child in children]
        a = operands[0]
        if op == "!":
            ins = f"xor i1 {a}, true"
        elif op in ("&&", "||"):
            opcode = "and" if op == "&&" else "or"
            ins = f"{opcode} i1 {a}, {operands[1]}"
        elif op == "if":
            ins = f"select i1 {a}, i1 {operands[1]}, i1 {operands[2]}"
        else:
            raise ValueError(f"unknown operator {op}")
        reg = f"%v{len(code)}"
        code.append(f"  {reg} = {ins}")
        return reg

    args = ", ".join(f"i32 %in_{a}" for a in contract.args)
    prelude = [f"define i32 @{contract.name}({args}) {{", "entry:"]
    prelude.extend(f"  %{arg} = trunc i32 %in_{arg} to i1" for arg in contract.args)
    result = emit(contract.body)
    return "\n".join([*prelude, *code, f"  %ret = zext i1 {result} to i32", "  ret i32 %ret", "}", ""])


def adapter(contract):
    n = len(contract.args)
    types = ", ".join("unsigned" for _ in range(n))
    args = ", ".join(f"bits[{i}]" for i in range(n))
    return f"""#include <stdio.h>
extern unsigned {contract.name}({types});
int main(int argc, char **argv) {{
    unsigned bits[{n}];
    if (argc != {n+1}) return 2;
    for (int i = 0; i < {n}; ++i) {{
        const char *x = argv[i+1];
        if ((*x != '0' && *x != '1') || x[1]) return 2;
        bits[i] = (unsigned)(*x - '0');
    }}
    printf("%u\\n", {contract.name}({args}));
    return 0;
}}
"""


def exercise(contract, work):
    clang = ["/usr/bin/xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=15.0", "-O3"]
    obj = work / "body.o"
    program = work / "program"
    subprocess.run([*clang, "-Wno-override-module", "-x", "ir", "-", "-c", "-o", obj],
                   input=lower(contract).encode(), timeout=60, check=True)
    subprocess.run([*clang, obj, "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-x", "c", "-", "-o", program], input=adapter(contract).encode(),
                   timeout=60, check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], timeout=30, check=True)
    rows = []
    for bits, actual, expected in contract.table():
        inputs = [str(int(bit)) for bit in bits]
        result = subprocess.run([program, *inputs], capture_output=True, timeout=10, check=True)
        if result.stderr or result.stdout != f"{int(actual)}\n".encode() or actual != expected:
            raise ValueError(f"compiled output differs for {inputs}")
        rows.append([*inputs, str(int(actual))])
    return program, rows


def build(path, checker, output, cache=None):
    if os.path.lexists(output):
        raise ValueError("choose a new output file")
    original, identity = check.snapshot(path, checker)
    report = check.check(path, checker, cache)
    if any(report[k] != v for k, v in identity.items()):
        raise ValueError("contract or kernel changed before the build")
    contract = Parser(original).parse()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        binary, rows = exercise(contract, Path(tmp))
        report.update(backend="llvm-bool", observations=rows,
                      macho_sha256=check.install.digest(binary),
                      llvm_sha256=check.sha(lower(contract).encode()))
        if check.snapshot(path, checker) != (original, identity):
            raise ValueError("contract or kernel changed during the build")
        os.link(binary, output)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--checker", type=Path, required=True)
    cli.add_argument("--cache", type=Path, help="trusted private receipt directory")
    cli.add_argument("-o", type=Path, required=True)
    args = cli.parse_args()
    try:
        print(json.dumps(build(args.source, args.checker, args.o, args.cache), sort_keys=True))
    except check.Rejected as exc:
        cli.exit(1, f"rejected: {exc}\n")
    except check.ERRORS as exc:
        cli.exit(2, f"build failed: {exc}\n")
