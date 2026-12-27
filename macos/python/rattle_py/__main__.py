# SPDX-License-Identifier: Apache-2.0
import argparse
import json
import subprocess

from . import RattleError, load, wheel, wrapper

parser = argparse.ArgumentParser(description="Check a module or generate a scalar wrapper or native wheel.")
sub = parser.add_subparsers(dest="command", required=True)
for command in ("wrapper", "wheel", "check"):
    cmd = sub.add_parser(command)
    cmd.add_argument("source", help="single .rt module")
    if command != "check":
        cmd.add_argument("-o", "--output", required=True, help="output directory")
    if command != "wrapper":
        cmd.add_argument("--prefix", help="native bootstrap prefix")
        cmd.add_argument("--driver", help="path to macos/bootstrap/build.py")
        cmd.add_argument("--executable", help="trusted prelinked program built from wrapper")
        cmd.add_argument("--llvm", action="store_true", help="compile pure u32 exports with LLVM O3")
        cmd.add_argument("--timeout", type=float, default=5, help="call timeout in seconds")
args = vars(parser.parse_args())
try:
    command = args.pop("command")
    source = args.pop("source")
    if command == "check":
        module = load(source, **args)
        print(json.dumps({"mode": "llvm-u32" if args["llvm"] else
                          "prelinked" if args["executable"] else "bootstrap",
                          "exports": [getattr(module, name).__doc__ for name in module.__all__]}))
    else:
        fn = wrapper if command == "wrapper" else wheel
        print(fn(source, args.pop("output"), **args))
except (OSError, ValueError, RattleError, subprocess.SubprocessError) as err:
    parser.exit(1, f"rattle-py: {err}\n")
