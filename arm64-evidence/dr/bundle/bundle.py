#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build, check and run a bundle: a source, its ARM64 Linux file, and the proof that joins them.

usage: bundle.py [--tree TREE] [--project FOLDER] build SOURCE -o BUNDLE
       bundle.py [--tree TREE] [--project FOLDER] check BUNDLE [--source SOURCE]
       bundle.py [--tree TREE] [--project FOLDER] run BUNDLE [--source SOURCE] [--runner PROGRAM]

ANTT names the checker, and TREE (or BUNDLE_TREE) the folder that ../contract/tree.sh prepares. FOLDER is the project of TREE
that holds the theory, `contract` unless it is named. A refusal is one line that starts with REFUSED, and exit status 1.
Only a success prints a line that starts with PASS.

A bundle isn't believed. `check` takes the source and the program from it, writes the proof's data from them again, has AnTT
check the certificate, and only then compares the rest of the bundle with what it made itself. `run` does all of that, and
then runs a private copy of the bytes that it checked."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "contract/data.py"
EXITS = HERE.parent / "cases/Exits.antt"
LOOP = HERE.parents[1] / "loop"
PROFILE = "aarch64-linux-closed-main"
ENTRY = "main"
LIMITS = ["--step-limit", "400000000000", "--memory-limit", "9GiB"]
MODULES = ["Given", "Lowered", "Hints", "Pieces"]
# Every file of a bundle, with the most bytes that it may have.
FILES = {"source.rt": 1 << 16, "program": 1 << 22, "report.json": 1 << 16, "check.log": 1 << 16,
         **{f"proof/{module}.antt": 1 << 24 for module in MODULES}}
THEOREMS = ["BoundImage.Certificate.is_bound", "BoundImage.Exits.promises_status", "BoundImage.Exits.starts_at_header_entry",
            "BoundImage.Exits.ends_with_status", "BoundImage.Exits.is_not_endless", "BoundImage.Row.is_in_report"]
ROW = """-- SPDX-License-Identifier: Apache-2.0

-- What report.json says of the status.

from BoundImage.Certificate use status
from std.Path use refl, ◌≡◌

pub is_in_report : status ≡ {}
is_in_report = refl
"""


class Refused(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def call(command, seconds=900, **more):
    """Runs COMMAND in its own group, so that nothing of it is left when its time is over."""
    with subprocess.Popen(list(map(str, command)), stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                          **more) as process:
        try:
            out, err = process.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            raise Refused(f"{Path(command[0]).name} took more than {seconds} seconds")
        finally:
            if process.returncode is None: os.killpg(process.pid, signal.SIGKILL)
    return process.returncode, out, err


# ## Reading what others wrote

def read_file(path, most, folder=None):
    """The bytes of a plain file. A link, a pipe and a file with more than MOST bytes are refused."""
    name = Path(path).name
    try:
        file = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    except (OSError, ValueError) as error:
        raise Refused(f"{name} can't be read as a plain file ({getattr(error, 'strerror', error)})")
    with os.fdopen(file, "rb") as opened:
        if not stat.S_ISREG(os.fstat(file).st_mode): raise Refused(f"{name} isn't a plain file")
        data = opened.read(most + 1)
    if len(data) > most: raise Refused(f"{name} has more than {most} bytes")
    return data


def readable(source):
    """Refuses bytes that are no text at all."""
    if not source.strip(): raise Refused("the source is empty")
    try:
        source.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("the source isn't UTF-8")


def read_bundle(path):
    """Every file of the bundle, read once. What is checked, compared and run later are these bytes."""
    found = {}
    for part in ["", "proof"]:
        prefix = part and part + "/"
        try:
            folder = os.open(path / part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError as error:
            raise Refused(f"{prefix or 'the bundle'} isn't a folder ({error.strerror})")
        try:
            names = {prefix + name for name in os.listdir(folder)}
            wanted = {name for name in FILES if name.startswith(prefix) and "/" not in name[len(prefix):]}
            if not part: wanted.add("proof")
            if names != wanted:
                raise Refused("the bundle doesn't have the right files: "
                              + ", ".join([f"no {name}" for name in sorted(wanted - names)]
                                          + [f"also {name!r}" for name in sorted(names - wanted)]))
            for name in sorted(wanted - {"proof"}): found[name] = read_file(name[len(prefix):], FILES[name], folder)
        finally:
            os.close(folder)
    return found


def layout(program):
    """Refuses bytes from which the proof's data can't even be written. That they are the right ones is AnTT's to say."""
    if len(program) < 64 or program[:7] != b"\x7fELF\x02\x01\x01" or program[18:20] != b"\xb7\x00":
        raise Refused("the program isn't an ELF file for 64-bit ARM")
    count, = struct.unpack_from("<H", program, 56)
    if len(program) < 64 + 56 * count: raise Refused("the program is cut short")
    loads = sum(struct.unpack_from("<I", program, 64 + 56 * i) == (1,) for i in range(count))
    if loads != 3: raise Refused(f"the program has {loads} loadable segments, not three")


# ## The theory

class Theory:
    """One project of the tree and the checker, and the version that names both."""

    def __init__(self, antt, tree, project):
        self.antt, self.tree, self.root = antt, tree, tree / "rattle"
        self.project = self.root / project
        if not (self.project / "antt-project.json").is_file(): raise Refused(f"there is no project {self.project}")
        self.env = dict(os.environ, ANTT=str(antt), ANTT_CACHE_DIR=str(tree / "cache"), LC_ALL="C.UTF-8",
                        JOBS=os.environ.get("JOBS", "4"))
        self.modules = [path for path in sorted((self.project / "src").glob("*.antt"))
                        if path.stem not in {*MODULES, "Lib", "Readings"}]
        self.checker = re.search(r"\bsrc-[0-9a-f]{64}\b", call([antt, "--version"])[1].decode())
        if not self.checker: raise Refused("the checker doesn't say which sources it is built from")
        self.checker = self.checker[0]
        self.version = f"{PROFILE}-{self.digest()[:32]}"

    def digest(self):
        """Of all that a verdict rests on: this script and those that write the data, the sources of the checker, and each
        module of the project and of the projects that it reaches."""
        every = hashlib.sha256()

        def add(name, data): every.update(f"{name} {len(data)}\n".encode() + data)
        add("checker", self.checker.encode())
        for path in [Path(__file__).resolve(), DATA, LOOP / "literal.py", LOOP / "make.sh", EXITS, *self.modules]:
            add(path.name, path.read_bytes())
        seen, todo = set(), [self.project.resolve()]
        while todo:
            folder = todo.pop()
            if folder in seen: continue
            seen.add(folder)
            settings = json.loads((folder / "antt-project.json").read_text())
            add("project", json.dumps(dict(settings, name=""), sort_keys=True).encode())
            todo += [(folder / to).resolve() for _, to in sorted(settings.get("mounts", {}).items(), reverse=True)]
            if folder == self.project.resolve(): continue
            source = folder / settings.get("src", "src")
            for path in sorted(source.rglob("*.antt")): add(path.relative_to(source), path.read_bytes())
        for path in sorted((self.root / "bootstrap").glob("*.sh")): add(path.name, path.read_bytes())
        return every.hexdigest()

    def run_antt(self, *arguments):
        return call([self.antt, *arguments], cwd=self.root, env=self.env)


class Work:
    """A copy of the project for one source, in the tree while it is in use."""

    def __init__(self, theory, source):
        self.theory, self.source = theory, source

    def __enter__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="bundle-", dir=self.theory.root))
        self.src = self.folder / "src"
        self.src.mkdir()
        shutil.copy(self.theory.project / "antt-project.json", self.folder)
        for path in [*self.theory.modules, EXITS]: shutil.copy(path, self.src)
        names = {path.stem for path in self.src.glob("*.antt")} | {*MODULES, "Row"}
        (self.src / "Lib.antt").write_text("".join(f"pub mod {name}\n" for name in sorted(names)))
        (self.folder / "source.rt").write_bytes(self.source)
        return self

    def __exit__(self, *_):
        shutil.rmtree(self.folder)

    def script(self, path, *arguments, input=b""):
        with tempfile.TemporaryFile() as given:
            given.write(input)
            given.seek(0)
            code, _, err = call([sys.executable, "-I", path, *arguments], stdin=given)
        if code: raise Refused(err.decode(errors="replace").strip().splitlines()[-1][:300])

    def read_claim(self):
        """Has the front end read the source, and gives the number that main's contract names."""
        self.script(DATA, "given", self.folder / "source.rt", ENTRY, self.src)
        code, value, err = self.theory.run_antt("nf", *LIMITS[:2], self.src / "Lowering.antt", "value")
        if code: raise Refused("the front end can't read the source: " + err.decode(errors="replace")[-300:])
        try:
            self.script(DATA, "lowered", self.src, input=value)
        except Refused as reason:
            said = re.search(r'"(.*)"', str(reason))
            raise Refused(f"the front end refuses the source: {said[1] if said else reason}")
        contract = (self.src / "Lowered.antt").read_text().rpartition("; contract = ")[2]
        if "ensures = Contract.nothing" in contract: raise Refused("main has no `ensures` of its own")
        named = re.search(r"ensures = Contract\.equal Contract\.result \(Contract\.numeral (\d+)\)", contract)
        if not named: raise Refused("main's `ensures` isn't `result ≡` and a number")
        if "is_total = true" not in contract: raise Refused("main isn't `#[total]`")
        return int(named[1])

    def generate(self):
        """The generator's own file for the source, and what tells where it put each part. Both are kept in the tree, as AnTT
        keeps its cache there. A wrong one can only lead to a refusal."""
        kept = self.theory.tree / "made" / f"{self.theory.version}-{sha256(self.source)}"
        if not kept.is_dir():
            kept.parent.mkdir(exist_ok=True)
            stage = Path(tempfile.mkdtemp(dir=kept.parent))
            try:
                code, out, err = call(["bash", LOOP / "make.sh", self.theory.tree, "-", stage / "made"],
                                      env=dict(self.theory.env, PROJECT=self.folder.name))
                if code: raise Refused("the generator can't make a file: " + (out + err).decode(errors="replace")[-300:])
                try:
                    os.rename(stage / "made", kept)
                except OSError:  # another run was first
                    if not kept.is_dir(): raise
            finally:
                shutil.rmtree(stage)
        return (kept / "loop").read_bytes(), kept / "work.tgz"

    def write_data(self, program, work):
        """The modules that the certificate is about, from the source and from PROGRAM's own bytes."""
        file = self.folder / "program"
        file.write_bytes(program)
        self.script(LOOP / "literal.py", file, work, self.src, "")
        self.script(DATA, "given", self.folder / "source.rt", ENTRY, self.src, file)
        # The proof is about the numbers in these modules, so read them back without the scripts' help.
        back = self.folder / "back"
        self.script(LOOP / "literal.py", "write", self.src / "Pieces.antt", back)
        said = re.search(r"\nsource = \[([\d,\s]*)\]\n", (self.src / "Given.antt").read_text())
        if back.read_bytes() != program or bytes(map(int, said[1].split(","))) != self.source:
            raise Refused("the proof's data isn't about these bytes")

    def certify(self, status):
        """Has AnTT check the certificate, what it says of a run, and the status. Gives the lines that say so."""
        (self.src / "Row.antt").write_text(ROW.format(status))
        lines = []
        for module in ["Certificate", "Exits", "Row"]:
            path = f"{self.folder.name}/src/{module}.antt"
            code, out, err = self.theory.run_antt("check", *LIMITS, "-j", "2", path)
            text = (out + err).decode(errors="replace")
            summary = re.search(rf"^{re.escape(path)}: ([1-9]\d* declaration\(s\) admitted, 0 rejected, 0 with holes)", text, re.M)
            if code or not summary or re.search(r"^axiom |rests on.*axiom", text, re.M):
                errors = re.findall(r"^\S+\.antt:\d+:\d+: (?!note|warning|DependsOn)(\w+): (?:in `([^`]+)`)?", text, re.M)
                names = sorted({name or kind for kind, name in errors})
                raise Refused(f"AnTT refuses {module} at " + ", ".join(names) if names else
                              f"AnTT doesn't accept {module}: {text.strip()[-300:]}")
            lines.append(f"{module}.antt: {summary[1]}")
        return lines


# ## Bundles

def bundle_of(theory, source, program=None):
    """Every file of the one bundle that SOURCE and PROGRAM may have, once AnTT has accepted them. Without PROGRAM, the
    generator's file is taken."""
    readable(source)
    if program is not None: layout(program)
    with Work(theory, source) as work:
        status = work.read_claim()
        made, places = work.generate()
        program = made if program is None else program
        if len(program) != len(made): raise Refused("the program doesn't have the length of the generator's file")
        work.write_data(program, places)
        checked = work.certify(status)
        files = {"source.rt": source, "program": program,
                 **{f"proof/{module}.antt": (work.src / f"{module}.antt").read_bytes() for module in MODULES}}
    files["check.log"] = "\n".join([theory.version, f"checker {theory.checker}", *checked, ""]).encode()
    files["report.json"] = report(theory.version, files, status)
    return files, status


def report(version, files, status):
    digests = {name: sha256(data) for name, data in sorted(files.items()) if name != "report.json"}
    return (json.dumps({"version": version, "entry": ENTRY, "status": status, "sha256": digests, "theorems": THEOREMS},
                       indent=2) + "\n").encode()


def build(theory, options):
    target = Path(os.path.abspath(options.output))
    if os.path.lexists(target): raise Refused("the output is there already")
    if not target.parent.is_dir(): raise Refused("the output's folder isn't there")
    files, status = bundle_of(theory, read_file(options.source, FILES["source.rt"]))
    # It gets its name when it is whole, so that a build which stops leaves no bundle.
    stage = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    try:
        (stage / "proof").mkdir()
        for name, data in files.items(): (stage / name).write_bytes(data)
        (stage / "program").chmod(0o755)
        stage.chmod(0o755)
        if os.path.lexists(target): raise Refused("the output is there already")
        os.rename(stage, target)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return f"built {target.name}, status {status}, {theory.version}"


def checked(theory, options):
    found = read_bundle(Path(options.bundle))
    try:
        said = json.loads(found["report.json"])["version"]
    except (ValueError, KeyError, TypeError, RecursionError):
        said = None
    if not isinstance(said, str) or not re.fullmatch(PROFILE + "-[0-9a-f]{32}", said):
        raise Refused("report.json names no version")
    if said != theory.version: raise Refused(f"stale version: the bundle is of {said}, this is {theory.version}")
    if options.source and read_file(options.source, FILES["source.rt"]) != found["source.rt"]:
        raise Refused("the bundle is about another source")
    files, status = bundle_of(theory, found["source.rt"], found["program"])
    for name in sorted(FILES):
        if files[name] != found[name]: raise Refused(f"noncanonical {name}")
    return files["program"], status


def check(theory, options):
    _, status = checked(theory, options)
    return f"checked {Path(options.bundle).name}, status {status}, {theory.version}"


def run(theory, options):
    if not options.runner and platform.machine() not in {"aarch64", "arm64"}:
        raise Refused("this machine can't run ARM64 files, so name a --runner")
    program, status = checked(theory, options)
    with tempfile.TemporaryDirectory(prefix="bundle-run-") as folder:
        file = Path(folder) / "program"
        file.write_bytes(program)
        file.chmod(0o500)
        code, _, _ = call([*([options.runner] if options.runner else []), file], 60, env={}, stdin=subprocess.DEVNULL)
    if code != status: raise Refused(f"the program ended with {code}, not {status}")
    return f"ran {Path(options.bundle).name}, status {code}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tree", default=os.environ.get("BUNDLE_TREE"))
    parser.add_argument("--project", default="contract")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("build")
    one.add_argument("source")
    one.add_argument("-o", dest="output", required=True)
    for name in ["check", "run"]:
        one = commands.add_parser(name)
        one.add_argument("bundle")
        one.add_argument("--source")
        if name == "run": one.add_argument("--runner")
    options = parser.parse_args()
    if not options.tree or not os.environ.get("ANTT"): parser.error("ANTT and --tree (or BUNDLE_TREE) are needed")
    try:
        theory = Theory(Path(os.environ["ANTT"]).resolve(), Path(options.tree).resolve(), options.project)
        print("PASS", {"build": build, "check": check, "run": run}[options.command](theory, options))
    except Refused as reason:
        print("REFUSED", " ".join(str(reason).split()))
        sys.exit(1)


if __name__ == "__main__":
    main()
