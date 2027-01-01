# SPDX-License-Identifier: Apache-2.0
import argparse
import json
import subprocess

from . import RattleError, live, load, wheel, wrapper

parser = argparse.ArgumentParser(description="Check a module, generate a scalar wrapper or native wheel, or run a project live.")
sub = parser.add_subparsers(dest="command", required=True)
sub.add_parser("doctor", help="probe the Mac kit selected on PATH")
for command in ("wrapper", "wheel", "check"):
    cmd = sub.add_parser(command)
    cmd.add_argument("source", help="single .rt module")
    if command != "check":
        cmd.add_argument("-o", "--output", required=True, help="output directory")
    if command != "wrapper":
        cmd.add_argument("--prefix", help="native bootstrap prefix")
        cmd.add_argument("--driver", help="path to macos/bootstrap/build.py")
        cmd.add_argument("--executable", help="trusted prelinked program built from wrapper")
        cmd.add_argument("--checked", action="store_true", help="prove the module before building it")
        cmd.add_argument("--llvm", action="store_true", help="compile pure u32 exports with LLVM O3")
        cmd.add_argument("--timeout", type=float, default=5, help="call timeout in seconds")
for command, text in (("live", "serve a project's page until Ctrl-C"),
                      ("trace", "print where the elements of a project's page were made, as JSON")):
    cmd = sub.add_parser(command, help=text)
    cmd.add_argument("project", help=".rt file or .crates list")
    cmd.add_argument("--prefix", help="native bootstrap prefix")
    cmd.add_argument("--driver", help="path to macos/bootstrap/build.py")
    cmd.add_argument("--database", help="keep the program's state in this file")
    if command == "trace":
        cmd.add_argument("--send", action="append", default=[], metavar="ACTION", help="run this action first")
        cmd.add_argument("--action", help="only the elements that offer this action")
args = vars(parser.parse_args())
try:
    command = args.pop("command")
    if command == "doctor":
        from ._kit import doctor
        print(json.dumps(doctor(), indent=2))
        parser.exit(0)
    if command in ("live", "trace"):
        sent, action = args.pop("send", []), args.pop("action", None)
        with live.start(args.pop("project"), **args) as app:
            if command == "live":
                print(json.dumps({"url": app.url}), flush=True)
                app.wait()
            else:
                for name in sent:
                    app.send(name)
                print(json.dumps(app.trace(action), indent=2))
        parser.exit(0)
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
except KeyboardInterrupt:
    pass
