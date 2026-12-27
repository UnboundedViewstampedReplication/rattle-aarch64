# SPDX-License-Identifier: Apache-2.0
import argparse
import subprocess

from . import RattleError, wheel, wrapper

parser = argparse.ArgumentParser(description="Generate a standalone Rattle wrapper or native Python wheel.")
sub = parser.add_subparsers(dest="command", required=True)
for command in ("wrapper", "wheel"):
    cmd = sub.add_parser(command)
    cmd.add_argument("source", help="single .rt module")
    cmd.add_argument("-o", "--output", required=True, help="output directory")
cmd.add_argument("--prefix", help="native bootstrap prefix")
cmd.add_argument("--driver", help="path to macos/bootstrap/build.py")
cmd.add_argument("--executable", help="trusted prelinked program built from wrapper")
cmd.add_argument("--timeout", type=float, default=5, help="call timeout in seconds")
args = vars(parser.parse_args())
try:
    fn = wrapper if args.pop("command") == "wrapper" else wheel
    source, output = args.pop("source"), args.pop("output")
    print(fn(source, output, **args))
except (OSError, ValueError, RattleError, subprocess.SubprocessError) as err:
    parser.exit(1, f"rattle-py: {err}\n")
