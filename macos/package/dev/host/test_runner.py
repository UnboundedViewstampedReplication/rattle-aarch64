#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Discover and run a trusted crate's #[test] functions on Apple Silicon.

Runs without proof checking. A .crates file tests the last crate unless --workspace is set.
A Maraca workspace tests every member with its local dependencies.
"""
import argparse
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "macos")]

# Keep these in sync with bazel/harness/protocol.rt and bazel/run_tests.sh.
PASSED, RETURNED_ERROR, NO_SUCH_TEST = 50, 51, 52
LIBS = "core,os,access,heap,global,alloc,std"


def parse_list(text):
    """The host writes ID NAME [ignored | panics [HEX_MESSAGE]]."""
    seen = set()
    for line in text.splitlines():
        match = re.fullmatch(r"([0-9a-f]{16}) (\S+)(?: (ignored|panics(?: (?:[0-9a-f]{2})*)?))?", line)
        if not match or match[1] in seen:
            raise ValueError(f"invalid or repeated test: {line!r}")
        seen.add(match[1])
        yield match[1], match[2], match[3] or ""


def failure(status, expected, errors):
    if expected.startswith("panics") and status == -signal.SIGILL:
        wanted = bytes.fromhex(expected[len("panics"):])
        if not wanted:
            return None
        # A diagnostic or message from another test must not satisfy this one.
        markers = list(re.finditer(rb"^panicked(?: at [^\n]*:\n|: )", errors, re.M))
        if markers and wanted in errors[markers[-1].end():].removesuffix(b"\n"):
            return None
        return "panicked without the expected message"
    if status == PASSED:
        return "did not panic" if expected else None
    return {RETURNED_ERROR: "returned an error", NO_SUCH_TEST: "missing from both harnesses",
            -signal.SIGILL: "panicked", -signal.SIGTRAP: "ran out of room"}.get(
                status, f"signal {-status}" if status < 0 else f"exit status {status}")


class Suite:
    def __init__(self, source, work, cwd):
        self.cwd = cwd
        self.source = source
        self.work = work
        library = KIT / "lib"
        self.files = {n: (library / f"{n}.interface", library / f"{n}.codegen-interface")
                      for n in LIBS.split(",")}
        self.objects = [library / f"{n}.object" for n in self.files]
        self.harnesses = {}

    def inputs(self, name, deps):
        args = ["--library-crates", LIBS, "--crate-name", name]
        for dep in deps:
            interface, codegen = self.files[dep]
            args.extend(["--interface", interface, "--codegen-interface", codegen])
        return args

    def compile(self, tool, *args):
        subprocess.run([KIT / "bin" / tool, *args], cwd=self.source.parent,
                       stdin=subprocess.DEVNULL, stdout=sys.stderr, check=True)

    def discover(self, crate_name, listing, selection, units=None):
        import cross
        many = units is not None
        if not many:
            units = cross.project(self.source)
        if crate_name is not None:
            if (self.source.suffix != ".rt" or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", crate_name)
                    or crate_name in cross.RESERVED or crate_name in self.files):
                raise ValueError("--crate-name needs a single .rt and a valid non-library name")
            units[0] = (crate_name, *units[0][1:])
        self.root = units[-1][0]
        for name, path, deps in units:
            args = self.inputs(name, deps)
            root = self.source.parent / path
            if name == self.root:
                args.append("--tests")
                tests = self.work / "tests.txt"
                self.compile("rattle-host", "test-list", *args, "--output", tests, root)
                rows = list(parse_list(tests.read_text(encoding="utf-8")))
                if not rows:
                    if many:
                        return []
                    raise ValueError(f"{name} has no tests")
                if selection is not None:
                    exact = [row for row in rows if row[0] == selection]
                    rows = exact or [row for row in rows if selection in row[1]]
                    if not rows:
                        if many:
                            return []
                        raise ValueError(f"no tests match {selection!r}")
                if listing:
                    return rows
            base = self.work / name
            interface, codegen = self.files[name] = (base.with_suffix(".rti"), base.with_suffix(".rtc"))
            self.compile("rattle-bootstrap", "interface", *args, "--output", interface,
                         "--codegen-output", codegen, root)
            if not listing:
                obj = base.with_suffix(".object")
                self.compile("rattle-bootstrap", "object", *args, "--baseline", "--output", obj, root)
                self.objects.append(obj)
        return rows

    def harness(self, kind):
        if kind not in self.harnesses:
            folder = self.work / kind
            folder.mkdir()
            name = "test_harness"
            while name in self.files:
                name += "_"
            obj, elf, binary = folder / "test.object", folder / "test.elf", folder / "test"
            self.compile("rattle-bootstrap", "object", *self.inputs(name, ["core", "std", self.root]),
                         "--baseline", "--output", obj, HERE / f"{kind}.rt")
            self.compile("rattle-bootstrap", "link", "--library-crates", LIBS, "--crate-name", name,
                         "--unproved", "--output", elf, *self.objects, obj)
            self.compile("rattle-native", "--image", elf, "-o", binary)
            self.harnesses[kind] = binary
        return self.harnesses[kind]

    def run_one(self, ident, expected, timeout):
        for kind in ("plain", "with_io"):
            binary = self.harness(kind)
            try:
                result = subprocess.run([binary, ident], cwd=self.cwd, stdin=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE, timeout=timeout)
            except subprocess.TimeoutExpired as error:
                sys.stderr.buffer.write(error.stderr or b"")
                return f"timed out after {timeout}s"
            if result.returncode != NO_SUCH_TEST:
                break
        reason = failure(result.returncode, expected, result.stderr)
        if reason or not expected:
            sys.stderr.buffer.write(result.stderr)
        return reason


def run(args, work):
    source = args.source.resolve(strict=True)
    crate, cwd, plans = args.crate_name, None, None
    if source.is_dir() or source.name == "maraca.toml":
        if crate is not None:
            raise ValueError("a Maraca starter takes its crate name from maraca.toml")
        if sys.version_info < (3, 11):
            raise ValueError("reading maraca.toml requires Python 3.11 or newer")
        import starter
        cwd = source if source.is_dir() else source.parent
        if not (cwd / "maraca.toml").is_file():
            raise ValueError(f"no maraca.toml in {cwd}, specify a .rt file or .crates project")
        import workspace
        source = cwd / "maraca.toml"
        plans = workspace.workspace(cwd)
        if plans is None:
            source, crate = starter.prepare(cwd, work / "starter")
    elif source.suffix == ".crates" and args.workspace:
        import workspace
        plans = workspace.crates(source)
    elif source.suffix not in (".rt", ".crates"):
        raise ValueError("expected a .rt file, .crates project or Maraca binary starter")
    if args.workspace and not plans:
        raise ValueError("--workspace needs a .crates file or a Maraca workspace")
    tests = []
    for index, (units, directory) in enumerate(plans or [(None, cwd)]):
        folder = work / str(index)
        folder.mkdir()
        suite = Suite(source, folder, directory)
        for row in suite.discover(crate, args.list, args.filter, units):
            tests.append((suite, *row))
    if args.filter:
        tests = [row for row in tests if row[1] == args.filter] or tests
    if not tests:
        raise ValueError(f"no tests match {args.filter!r}" if args.filter else "workspace has no tests")
    if not args.list:
        print("rattle-mac test: running tests without proof checking", file=sys.stderr)
    passed = failed = ignored = 0
    for suite, ident, name, expected in tests:
        if args.list:
            print(f"{ident} {name}" + (f" {expected}" if expected else ""))
        elif expected == "ignored":
            print(f"ignored {name}", flush=True)
            ignored += 1
        else:
            reason = suite.run_one(ident, expected, args.timeout)
            if reason:
                print(f"FAILED  {name}: {reason}", flush=True)
                failed += 1
            else:
                print(f"ok      {name}", flush=True)
                passed += 1
    if not args.list:
        print(f"{passed} passed, {failed} failed, {ignored} ignored")
    return int(bool(failed))


def main():
    parser = argparse.ArgumentParser(prog="rattle-mac test", description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path, nargs="?", default=Path("."), metavar="INPUT",
                        help=".rt, .crates or Maraca workspace or binary starter (default: current directory)")
    parser.add_argument("--crate-name", help="name for a single file (default: app)")
    parser.add_argument("--workspace", action="store_true", help="test all .crates entries or Maraca members")
    parser.add_argument("--list", action="store_true", help="print the compiler's test list without running it")
    parser.add_argument("--filter", metavar="TEXT", help="run names containing TEXT or one exact test ID")
    parser.add_argument("--timeout", type=int, default=60, help="seconds per test (default: 60)")
    args = parser.parse_args()
    if args.filter == "":
        parser.error("--filter must not be empty")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            return run(args, Path(tmp).resolve())
    except subprocess.CalledProcessError as error:
        print(f"rattle-mac test: {error.cmd[0].name} {error.cmd[1]} failed ({error.returncode})", file=sys.stderr)
    except (ValueError, OSError) as error:
        print(f"rattle-mac test: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
