#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Resolve an address in a running Rattle program to its function, MIR and source.

  python3 resolve.py record PREFIX PROJECT.crates RECORD     # build and keep what was built
  python3 resolve.py attach RECORD [--program OTHER]         # then type addresses in hex

attach starts RECORD/program with the argument "probe" (see loaded/probe), takes
its load address from vmmap, and checks that the code in its memory is the code
of the record before it answers. Every line of an answer says where it is from.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "bootstrap"), str(HERE.parent), str(HERE.parent / "trace")]
import build  # noqa: E402
import cross  # noqa: E402
import macho  # noqa: E402
import sources  # noqa: E402
import validate  # noqa: E402


def record(prefix, manifest, folder):
    """Build a project and keep the program, its ELF image, MIR and source."""
    manifest = manifest.resolve(strict=True)
    folder.mkdir()
    folder = folder.resolve()
    compiler, library = prefix.resolve() / "bin/rattle-bootstrap", prefix.resolve() / "lib"
    units = cross.project(manifest)
    for linux, output in ((True, "program.elf"), (False, "image.s")):
        build.compile_project(compiler, library, manifest, folder, folder / output, linux=linux)
    build.link(folder / "image.s", folder / "program")
    for name, root, deps in units:
        arguments = ["--library-crates", build.LIBS]
        for dep in deps:
            base = (folder if dep in [u[0] for u in units] else library) / dep
            arguments += ["--interface", f"{base}.interface", "--codegen-interface", f"{base}.codegen-interface"]
        build.run(compiler, "mir", *arguments, "--crate-name", name,
                  "--output", folder / f"{name}.mir", root, cwd=manifest.parent)
    for path in sorted(manifest.parent.rglob("*")):
        if path.suffix in (".rt", ".crates") and path.is_file() and folder not in path.parents:
            copy = folder / "src" / path.relative_to(manifest.parent)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy)
    (folder / "record.json").write_text(json.dumps({
        "project": str(manifest.parent), "crates": {name: root.as_posix() for name, root, _ in units},
        "program_sha256": sources.sha((folder / "program").read_bytes()),
        "elf_sha256": sources.sha((folder / "program.elf").read_bytes())}, indent=2) + "\n")


class Refused(ValueError):
    pass


class Attached:
    """A running program in probe mode, checked against a record."""

    def __init__(self, folder, program=None):
        self.folder = Path(folder).resolve()
        self.record = json.loads((self.folder / "record.json").read_text())
        for name, key in (("program", "program_sha256"), ("program.elf", "elf_sha256")):
            if sources.sha((self.folder / name).read_bytes()) != self.record[key]:
                raise Refused(f"the recorded {name} has changed")
        program = Path(program).resolve() if program else self.folder / "program"
        self.symbols = validate.symbols(self.folder / "program.elf")
        with (self.folder / "program.elf").open("rb") as f:
            data = f.read()
        self.code = {name: data[at:at + size] for name, _, size, at in validate._functions(data)}
        segments = macho.layout(self.folder / "program", 2)[0]
        self.anchor, text = segments["__RRO"][0], segments["__RTEXT"][0]
        self.process = subprocess.Popen([str(program), "probe"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True)
        try:
            maps = subprocess.run(["/usr/bin/vmmap", str(self.process.pid)], capture_output=True,
                                  text=True, timeout=300, check=True).stdout
            found = re.search(r"^__RTEXT\s+([0-9a-f]+)-", maps, re.M)
            if not found:
                raise Refused("the running program has no Rattle code segment")
            self.slide = int(found[1], 16) - text
        except BaseException:
            self.close()
            raise

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()

    def memory(self, address, length):
        self.process.stdin.write(f"{address} {length // 4}\n")
        self.process.stdin.flush()
        words = self.process.stdout.readline().split()
        if len(words) != length // 4:
            raise Refused("the program did not answer with its memory")
        return b"".join(int(w).to_bytes(4, "little") for w in words)

    def resolve(self, address):
        """Lines of (text, where it comes from) for an address in this process."""
        offset = address - self.slide - self.anchor
        found = [s for s in self.symbols if s[1] <= offset < s[1] + s[2]]
        if not found:
            raise Refused(f"no recorded function holds {address:#x}")
        name, start, size = found[0]
        loaded = self.memory(self.slide + self.anchor + start, size)
        if loaded != self.code[name]:
            raise Refused(f"the loaded code of {name} differs from the recorded build")
        lines = [(f"loaded at slide {self.slide:#x}", "vmmap"),
                 (f"{name} + {offset - start:#x} of {size:#x} bytes", "symbol table of the recorded ELF image"),
                 (f"all {size} bytes in memory equal the recorded ones", "memory of the running program")]
        function = name.removesuffix(".thunk")
        crate = function.split("::")[0]
        root = self.record["crates"].get(crate)
        if not root:
            lines.append(("library code, no MIR or source in this record", "record"))
            return lines
        mir = subprocess.run(["node", str(HERE / "mir_function.mjs"), function, str(self.folder / f"{crate}.mir")],
                             capture_output=True, text=True, timeout=60)
        if mir.returncode:
            lines.append((mir.stderr.strip(), f"MIR of crate {crate}"))
        else:
            for at, statement in enumerate(json.loads(mir.stdout)["body"]):
                lines.append((f"{at:3} {json.dumps(statement, separators=(',', ':'))}", f"recorded MIR of {function}"))
        lines += self.source(root, function)
        return lines

    def source(self, root, function):
        """The declaration as recorded, found by name in the text of the crate root."""
        short = function.split("::", 1)[1]
        try:
            first, text = sources.excerpt(self.folder / "src" / root, short)
        except ValueError as error:
            return [(str(error), "textual search of the crate root")]
        current = Path(self.record["project"]) / root
        try:
            unchanged = sources.excerpt(current, short)[1] == text
        except (OSError, ValueError):
            unchanged = False
        origin = "recorded source" if unchanged else "recorded revision, the current file differs"
        return [(f"{root}:{first + n} {line}", f"{origin} (found by name, no debug data)")
                for n, line in enumerate(text.splitlines())]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("record")
    for name in ("prefix", "manifest", "folder"):
        make.add_argument(name, type=Path)
    use = commands.add_parser("attach")
    use.add_argument("folder", type=Path)
    use.add_argument("--program", type=Path, help="run this program instead of the recorded one")
    args = parser.parse_args()
    try:
        if args.command == "record":
            record(args.prefix, args.manifest, args.folder)
            return 0
        attached = Attached(args.folder, args.program)
        try:
            print(f"code is loaded at slide {attached.slide:#x}; functions:")
            for name, start, size in attached.symbols:
                if name.split("::")[0] in attached.record["crates"]:
                    print(f"  {attached.slide + attached.anchor + start:#x} {size:6} {name}")
            for line in sys.stdin:
                try:
                    for text, origin in attached.resolve(int(line.strip(), 16)):
                        print(f"{text}    [{origin}]")
                except ValueError as error:
                    print(f"refused: {error}")
                sys.stdout.flush()
        finally:
            attached.close()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"resolve: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
