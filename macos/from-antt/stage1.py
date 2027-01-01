#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the stage-1 compiler on an Apple Silicon Mac, from sources and no Rattle compiler.

python3 -B macos/from-antt/stage1.py WORK --vendor DIR [--jobs N] [--program MAIN.rt] [--page BYTES]

It does what `bootstrap.sh` does up to stage 1 (steps.sh, mounts/generate.sh, stage0.sh,
modules.sh and assemble.sh, in one process), then makes a Mach-O with the native writer.
WORK holds a copy of the tracked sources; a second run goes on where the last one stopped.
DIR is what `cargo vendor` makes of antt/Cargo.lock; nothing is downloaded.
Then that compiler compiles the standard library and test.rt, and the program's output is compared.
With --program it compiles core and that one file instead of the compiler, and stops there.
"""
import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LIMITS = ["--step-limit", "400000000000"]
MEMORY = ["--memory-limit", "256GiB"]


# Every executable that a sample of the processes below this one has shown.
SEEN = set()


def watch():
    """What the processes that the script started have started in turn. A very short one can be missed."""
    while True:
        rows = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,comm="], capture_output=True, text=True).stdout
        below, parents = {}, {os.getpid()}
        for row in rows.splitlines():
            pid, parent, path = (row.split(None, 2) + ["?"])[:3]
            below.setdefault(int(parent), []).append((int(pid), path.strip()))
        while parents:
            for pid, path in below.get(parents.pop(), []):
                # An exiting process shows only "(name)", with no path to judge.
                if path != "/bin/ps" and not path.startswith("("):
                    SEEN.add(path)
                parents.add(pid)
        time.sleep(0.5)


class Failure(Exception):
    pass


# ---- Processes. Every one that the script starts goes through here.

STARTED = collections.OrderedDict()
JOBS_LOG = []
LOCK = threading.Lock()


def run(command, cwd=None, stdin=None, stdout=None, stderr=None, env=None, label=None, check=True):
    command = [str(part) for part in command]
    executable = shutil.which(command[0], path=(env or os.environ).get("PATH")) or command[0]
    began = time.monotonic()
    process = subprocess.Popen(command, cwd=cwd, env=env, executable=executable,
                               stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                               stdout=stdout, stderr=stderr)
    if stdin is not None:
        process.stdin.write(stdin)
        process.stdin.close()
    output = process.stdout.read() if stdout == subprocess.PIPE else None
    if output is not None:
        process.stdout.close()
    _, status, usage = os.wait4(process.pid, 0)
    process.returncode = os.waitstatus_to_exitcode(status)
    ended = time.monotonic()
    with LOCK:
        STARTED[executable] = STARTED.get(executable, 0) + 1
        JOBS_LOG.append((label or os.path.basename(command[0]), began, ended,
                         usage.ru_utime + usage.ru_stime, usage.ru_maxrss))
    if check and process.returncode:
        raise Failure(f"{label or command[0]}: exit {process.returncode}")
    return process.returncode, output


# ---- What has to be there before anything is built

NEEDS_DISK, NEEDS_MEMORY = 10, 14   # GiB; a run took 6.75 of disk and, in its processes together, up to 13.5


def missing(work, vendor):
    """What the run would fail for hours later, found in seconds."""
    lacks = [f"the tool {tool}" for tool in ("git", "awk", "cargo", "rustc", "/usr/bin/xcrun", "/usr/bin/codesign")
             if not shutil.which(tool)]
    if (os.uname().sysname, os.uname().machine) != ("Darwin", "arm64"):
        lacks.append("an Apple Silicon Mac")
    elif int(os.uname().release.split(".")[0]) < 25:
        lacks.append("macOS 26 or newer")
    if shutil.which("/usr/bin/xcrun") and subprocess.run(["/usr/bin/xcrun", "--find", "clang"],
                                                         capture_output=True).returncode:
        lacks.append("Apple's command line tools (xcrun finds no clang)")
    if not vendor.is_dir():
        lacks.append(f"the folder of vendored crates {vendor}")
    free = shutil.disk_usage(work).free / 2**30
    if free < NEEDS_DISK:
        lacks.append(f"{NEEDS_DISK} GiB of free disk for {work} ({free:.0f} free)")
    if os.uname().sysname == "Darwin":
        sysctl = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize", "kern.memorystatus_level"],
                                capture_output=True, text=True).stdout.split()
        available = int(sysctl[0]) * int(sysctl[1]) / 100 / 2**30
        if available < NEEDS_MEMORY:
            lacks.append(f"{NEEDS_MEMORY} GiB of available memory ({available:.0f} of {int(sysctl[0]) / 2**30:.0f})")
    return lacks


# ---- Sources

def copy_sources(tree):
    def own_folder(to):
        shutil.copytree(HERE, to / "macos/from-antt", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    if tree.exists():
        own_folder(tree)
        return
    partial = tree.with_name(tree.name + ".partial")
    _, listed = run(["git", "-C", REPO, "ls-files", "-z", "--", "antt", "rattle", "x86-model", "macos"],
                    stdout=subprocess.PIPE)
    for name in filter(None, listed.decode().split("\0")):
        source, target = REPO / name, partial / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
    own_folder(partial)
    partial.rename(tree)


# ---- antt, which Cargo builds

def registry(lock):
    """The crates from outside, with their checksums."""
    return set(re.findall(r'name = "([^"]+)"\nversion = "([^"]+)"\nsource = "[^"]+"\nchecksum = "([0-9a-f]+)"',
                          read(lock)))


def vendored(vendor):
    return ["--offline", "--config", 'source.crates-io.replace-with="vendored-sources"',
            "--config", "source.vendored-sources.directory=" + json.dumps(str(vendor))]


def antt_source(tree, work, vendor):
    """antt's sources adapted to macOS, and Cargo's environment, after it has found every crate in VENDOR."""
    source = work / "antt-source"
    if not source.exists():
        sys.path.insert(0, str(tree / "macos/package/dev/host"))
        import compile as host
        host.adapt(tree, source)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CARGO_", "RUSTC", "RUSTFLAGS"))}
    env.update(CARGO_HOME=str(work / "cargo-home"), CARGO_NET_OFFLINE="true",
               CARGO_TARGET_DIR=str(work / "antt-target"))
    code, _ = run(["cargo", "tree", "--package", "antt", *vendored(vendor)], cwd=source / "antt", env=env,
                  stdout=subprocess.DEVNULL, label="cargo tree", check=False)
    if code:
        raise Failure(f"Cargo can't resolve antt from {vendor} (it says above what lacks)")
    return source, env


def build_antt(tree, work, vendor):
    """The sources with a build identity for macOS, so that antt's cache is shared between processes."""
    antt = work / "antt-bin/antt"
    if antt.exists():
        return antt
    source, env = antt_source(tree, work, vendor)
    with open(work / "antt-build.log", "wb") as log:
        run(["cargo", "build", "--release", "--package", "antt", *vendored(vendor)],
            cwd=source / "antt", env=env, stdout=log, stderr=log, label="cargo build antt")
    if registry(source / "antt/Cargo.lock") - registry(tree / "antt/Cargo.lock"):
        raise Failure("Cargo resolved a crate that antt's lock lacks")
    antt.parent.mkdir(exist_ok=True)
    shutil.copy2(work / "antt-target/release/antt", antt)
    return antt


# ---- The crates (steps.sh)

def read(path):
    return Path(path).read_text(encoding="utf-8")


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Crates:
    def __init__(self, rattle):
        self.rattle = rattle
        self.twins = dict(line.split()[:2] for line in read(rattle / "compiler/backend/aarch64/overlay").splitlines()
                          if line.strip() and not line.startswith("#"))

    def overlay(self, crate):
        twin = self.twins.get(crate.split(":")[0])
        return twin if twin and (self.rattle / twin.split(":")[0] / "BUILD.bazel").exists() else crate

    def dependencies(self, crate):
        listed = re.findall(r'^ *(?:deps = \[)?"//([^"]*)',
                            read(self.rattle / crate.split(":")[0] / "BUILD.bazel"), re.M)
        return ([] if crate == "library/core" else ["library/core"]) + [self.overlay(d) for d in listed]

    def closure(self, crate):
        order, seen = [], set()

        def visit(crate):
            seen.add(crate)
            for dependency in self.dependencies(crate):
                if dependency not in seen:
                    visit(dependency)
            order.append(crate)
        visit(self.overlay(crate))
        return order

    def root(self, crate):
        folder = crate.split(":")[0]
        for path in (f"{folder}/src/lib.rt", f"{folder}/src/main.rt", f"build/{folder}/src/lib.rt"):
            if (self.rattle / path).exists():
                return self.rattle / path
        raise Failure(f"no root file for {crate}")


def name_of(crate):
    return re.split(r"[/:]", crate)[-1]


# ---- Generated crates

def model_text(path):
    """The header of a file of the model of x86, and the rest."""
    lines = path.read_bytes().split(b"\n")
    header = []
    for number, line in enumerate(lines):
        if (number == 0 and not line.startswith(b"-- Copyright ")) or not re.fullmatch(rb"--( [^\r]*)?", line):
            header = []
            break
        header.append(line)
        if re.match(rb"-- (SPDX-License-Identifier: |Modified by )", line):
            break
    else:
        header = []
    return header, b"\n".join(lines[len(header):])


def checked_model(rattle, file, sum_):
    body = model_text(rattle / "../x86-model" / file)[1]
    if hashlib.sha256(body).hexdigest() != sum_:
        raise Failure(f"{file} differs from its lock")
    return body


def declare_module(folder, module):
    parent = folder
    for part in module[:-len(".antt")].split("/"):
        holder = Path(f"{parent}.antt")
        if not holder.exists():
            lib = parent / "Lib.antt"
            text = read(lib) if lib.exists() else ""
            if f"pub mod {part}" not in text.splitlines():
                write(lib, text + f"pub mod {part}\n")
        parent = parent / part


def write_call_table(rattle, folder):
    entries = [line.split() for line in read(rattle / "logic/linux/table/model.lock").splitlines()]
    for sum_, file in entries:
        module = file.split("/", 3)[3]
        body = checked_model(rattle, file, sum_).decode()
        write(folder / module, re.sub(r"\bX86(User)?\.([A-Z])", r"RattleCallTable.\2", body))
    for _, file in entries:
        declare_module(folder, file.split("/", 3)[3])


def antt_text(antt, rattle, print_file, env):
    _, out = run([antt, "nf", "--whole", "--no-cache", print_file, "text"], cwd=rattle, env=env,
                 stdout=subprocess.PIPE, label="listings")
    return out.decode().replace('"', "")


def files_below(folder, suffix):
    found = []
    for path, _, names in os.walk(folder, followlinks=True):
        found += [os.path.relpath(os.path.join(path, n), folder) for n in names if n.endswith(suffix)]
    return sorted(found)


def generate_sources(antt, rattle, crates, env):
    """steps.sh's generate_sources, but for the x86-64 listings, which the AArch64 twins replace."""
    tables = "compiler/backend/aarch64/tables"
    target = rattle / "build" / tables / "listings/src/lib.rt"
    write(target, read(rattle / tables / "listings/line.rt")
          + antt_text(antt, rattle, f"{tables}/assembly/src/Print.antt", env))

    write_call_table(rattle, rattle / "build/call-table/src")
    text = read(rattle / "bazel/BUILD.bazel")
    hashes = []
    for block in re.findall(r'name = "(?:compiler|stated)_logic".*?^\)', text, re.M | re.S):
        for label, library in re.findall(r'.*"//(.*)": "(.*)",', block):
            folder = label
            for old, new in (("antt:std", "antt/lib"), ("antt:native", "antt/lib/native"),
                             ("antt:reals", "antt/lib/reals"), ("antt:", "antt/port/")):
                if folder.startswith(old):
                    folder = new + folder[len(old):]
                    break
            if folder.startswith("logic/linux/table"):
                folder = "build/call-table" + folder[len("logic/linux/table"):]
            names = files_below(rattle / folder / "src", ".antt")
            contents = b"".join((rattle / folder / "src" / n).read_bytes() + b"\0" for n in names)
            digest = hashlib.sha256(struct.pack("<Q", len(contents)) + contents).hexdigest()
            hashes.append(" ".join([library, digest, *names]) + "\n")
    if not hashes:
        raise Failure("no logic libraries")
    write(rattle / "build/compiler/proving/logic-hashes/src/lib.rt",
          '#![dialect(Rust)]\npub const HASHES: &str = "' + "".join(hashes) + '";\n')

    lines = []
    for crate in crates.closure("compiler/cli/rattle"):
        if "cli/source-hash" in crate:
            continue
        root = crates.root(crate)
        for name in files_below(root.parent, ".rt"):
            path = (root.parent / name).relative_to(rattle).as_posix()
            lines.append(f"{hashlib.sha256((rattle / path).read_bytes()).hexdigest()}  "
                         + re.sub(r"^build/", "", path) + "\n")
    digest = hashlib.sha256("".join(sorted(lines)).encode()).hexdigest()[:16]
    write(rattle / "build/compiler/cli/source-hash/src/lib.rt",
          f'#![dialect(Rust)]\npub const HASH: &[u8] = b"{digest}";\n')


# ---- The mounts (mounts/generate.sh)

def shell_number(expression, known):
    """The value of a constant as the shell's arithmetic has it, or None."""
    if not re.fullmatch(r"[A-Za-z0-9_ ()<*/+-]+", expression):
        return None

    def token(match):
        word = match[0]
        if word[0].isdigit():
            return str(int(word, 16 if word.startswith("0x") else 8 if word[0] == "0" and word != "0" else 10))
        return str(known.get(word, 0))
    try:
        return eval(re.sub(r"\w+", token, expression).replace("/", "//"), {"__builtins__": {}})
    except (SyntaxError, ZeroDivisionError, ValueError):
        return None


def constant_lines(text):
    for line in text.splitlines():
        line = re.sub(r" as [a-z0-9]+", "", line)
        line = line.replace("u32::MAX", "((1<<32)-1)", 1).replace("i32::MAX", "((1<<31)-1)", 1)
        line = line.replace("i64::MAX", "((1<<62)-1+(1<<62))", 1)
        while True:
            line, count = re.subn(r"\b((0x)?[0-9a-f]+)_([0-9a-f])", r"\1\3", line, count=1)
            if not count:
                break
        match = re.match(r"(pub )?const ([A-Z0-9_]+): u[a-z0-9]+ = (.*);$", line)
        if match:
            yield match[2], match[3]


def constants(prefix, path, known):
    text = read(path)
    for name, value in re.findall(r"^use machine_constants::([A-Z0-9_]+) as ([A-Z0-9_]+);$", text, re.M):
        if name in known:
            known[value] = known[name]
    out = ""
    for name, value in constant_lines(text):
        number = shell_number(value, known)
        if number is None or number < 0 or number >= 1 << 63:
            raise Failure(f"{path}: can't compute {name}")
        known[name] = number
        out += f"\nabbrev pub {prefix}{name} : ℕ\n{prefix}{name} = {number}\n"
    return out


class Mounts:
    def __init__(self, rattle):
        self.rattle = rattle
        self.here = rattle / "bootstrap/mounts"
        self.out = rattle / "build/mounts"
        self.sources = [line.split() for line in read(self.here / "sources").splitlines()
                        if line.strip() and not line.startswith("#")]
        self.folder = {c[0]: c[2] for c in self.sources if c[1] == "folder"}
        self.known = {}
        self.seen = {}

    def prefix(self, file):
        path = file.removeprefix("src/")
        return "" if path == "lib.rt" else path.removesuffix(".rt").replace("/", "-") + "-"

    def write_types(self, crate):
        rattle, stand = self.rattle, self.here / "stand-ins" / crate / "types.antt"
        head = ("from Prim.Native.Nat use ℕ\nfrom RattleIntegers.Integer use ℤ\nfrom std.Bool use Bool\n"
                "from std.List use List\n")
        stand_in = read(stand).splitlines(True) if stand.exists() else []
        head += "".join(l for l in stand_in if re.match(r"(from|use) ", l))
        source = ""
        for _, kind, file, *names in self.sources:
            pass
        for row in self.sources:
            if row[0] == crate and row[1] == "types":
                source += f"#file {self.prefix(row[2])}. {' '.join(row[3:])}\n"
                source += read(rattle / self.folder[crate] / row[2])
        # macOS's awk refuses a bare conditional after print's comma, which GNU awk takes.
        program = read(self.here / "types.awk")
        bare = 'kind[name] == "enum" ? "data" : "record"'
        if program.count(bare) != 1:
            raise Failure("types.awk changed")
        _, body = run(["awk", program.replace(bare, f"({bare})")], stdin=source.encode(), stdout=subprocess.PIPE,
                      label="types.awk")
        head += body.decode() + "".join(l for l in stand_in if not re.match(r"(from|use) ", l))
        constants("", rattle / "compiler/limits/src/lib.rt", self.known)
        for name, value in constant_lines(read(rattle / "compiler/backend/machine/src/lib.rt")):
            number = shell_number(value, self.known)
            if number is not None:
                self.known[name] = number
        for row in self.sources:
            if row[0] == crate and row[1] == "constants":
                head += constants(self.prefix(row[2]), rattle / self.folder[crate] / row[2], self.known)
        return head

    def locate(self, crate, path):
        folder = self.rattle / self.folder[crate]
        for it in (self.here / "stand-ins" / crate / "specs" / f"{path}.antt", folder / "specs" / f"{path}.antt",
                   folder / "lemmas" / f"{path.removeprefix('Lemmas/')}.antt"):
            if it.is_file() and (folder / "lemmas" not in it.parents or path.startswith("Lemmas/")):
                return it
        return None

    def add(self, crate, parts):
        if crate not in self.folder:
            raise Failure(f"{crate} has no folder in mounts/sources")
        path, file = "", None
        for part in parts:
            found = self.locate(crate, f"{path}/{part}" if path else part)
            if not found:
                break
            path, file = f"{path}/{part}" if path else part, found
        if file and (crate, path) not in self.seen:
            self.seen[crate, path] = file
            self.follow(crate, path, file)

    def follow(self, crate, path, file):
        text = read(file)
        for it in sorted(set(re.findall(r"\bRattle\.[a-z0-9_]+\.specs[.A-Za-z0-9]*", text))):
            it = it.removeprefix("Rattle.")
            self.add(it.split(".")[0], it.partition(".specs")[2].replace(".", " ").split())
        for part in re.findall(r"^(?:pub )?mod (\w+)(?:[ \t]+--.*)?$", text, re.M):
            self.add(crate, path.replace("/", " ").split() + [part])

    def generate(self):
        rattle, out = self.rattle, self.out
        if (out / "done").exists():
            return
        shutil.rmtree(out, ignore_errors=True)
        model = rattle / "build/x86-model"
        for line in read(rattle / "compiler/backend/refinement/model/source/model.lock").splitlines():
            sum_, file = line.split()
            to = model / file.split("/")[0] / file.split("/", 3)[3]
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(checked_model(rattle, file, sum_))
        write_call_table(rattle, rattle / "build/call-table/src")
        for module in read(self.here / "modules").splitlines():
            for word in ([] if module.startswith("#") else module.split()):
                crate, _, rest = word.partition(".")
                self.add(crate, rest.replace(".", " ").split())
        missing = collections.defaultdict(list)
        for (crate, module), source in sorted(self.seen.items()):
            path = f"specs/{module}"
            src = out / crate / "src"
            link = src / f"{path}.antt"
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(os.path.relpath(source, link.parent))
            while "/" in path:
                parent = path.rsplit("/", 1)[0]
                if (crate, parent.removeprefix("specs/")) not in self.seen:
                    missing[src / f"{parent}.antt"].append(f"pub mod {path.rsplit('/', 1)[1]}\n")
                path = parent
        for file, lines in missing.items():
            file.parent.mkdir(parents=True, exist_ok=True)
            write(file, "".join(sorted(set(lines))))
        library = {}
        for top in ("logic", "compiler", "antt/lib", "antt/port"):
            for path, dirs, names in os.walk(rattle / top, followlinks=True):
                relative = os.path.relpath(path, rattle)
                if "antt-project.json" not in names or "/tests" in f"/{relative}/" or "aarch64/proofs/" in relative:
                    continue
                name = re.search(r'"name": *"([^"]*)', read(Path(path) / "antt-project.json"))[1]
                if library.setdefault(name, relative) != relative:
                    raise Failure(f"two libraries are named {name}")
        for crate in self.folder:
            src = out / crate / "src"
            src.mkdir(parents=True, exist_ok=True)
            if any(r[0] == crate and r[1] in ("types", "constants") for r in self.sources):
                write(src / "types.antt", self.write_types(crate))
            write(src / "Lib.antt", "".join(f"pub mod {n}\n" for n in sorted(p.stem for p in src.glob("*.antt"))
                                            if n != "Lib"))
            names = set()
            for path, _, files in os.walk(src):
                for file in files:
                    # As `grep -R`, which follows the links.
                    names.update(m[0] for m in re.finditer(
                        r"\bRattle\.[a-z0-9_]+\.|\b(?:Rattle[A-Za-z0-9]+|A64[A-Za-z]*|X86|X86User|std|native|text|"
                        r"reals|mathlib|seplogic)\.[A-Z]", read(Path(path) / file)))
            mounts = {f"Rattle.{crate}": "."}
            for name in sorted({re.sub(r"\.[A-Z]?$", "", n) for n in names}):
                if name.startswith("Rattle."):
                    if name != f"Rattle.{crate}":
                        mounts[name] = f"../{name.removeprefix('Rattle.')}"
                elif name in library:
                    mounts[name] = f"../../../{library[name]}"
            write(out / crate / "antt-project.json", json.dumps(
                {"name": f"Mounted_{crate}", "mounts": mounts, "native-extensions": ["nat", "char", "string"]},
                indent=2) + "\n")
        src = out / "listing/src"
        src.mkdir(parents=True)
        (src / "Listing.antt").symlink_to(f"../../../../bootstrap/mounts/listing/Listing.antt")
        for module in ("Inputs", "Launch", "Routines", "Vdso"):
            text = read(rattle / self.folder["runtime"] / f"specs/{module}.antt")
            text = re.sub(r"Rattle\.assembler\.specs\.Assembler\b", "RattleListing.Listing", text)
            write(src / f"{module}.antt", re.sub(r"Rattle\.runtime\.specs\.", "RattleListing.", text))
        write(src / "Lib.antt", "".join(f"pub mod {n}\n" for n in ("Inputs", "Launch", "Listing", "Routines", "Vdso")))
        project = read(out / "runtime/antt-project.json").replace("Mounted_runtime", "RattleListing")
        parsed = json.loads(project)
        parsed["mounts"].pop("Rattle.runtime", None)
        write(out / "listing/antt-project.json", json.dumps(parsed, indent=2) + "\n")
        write(out / "done", "")


# ---- Stage 0 (stage0.sh, modules.sh and assemble.sh)

class Project:
    """The project named Build, in which each step is a module."""

    def __init__(self, work, antt, imports, jobs, env):
        self.work, self.antt, self.imports, self.jobs, self.env = work, antt, imports, jobs, env
        (work / "src").mkdir(parents=True, exist_ok=True)
        (work / "src/Lib.antt").touch()
        self.lock = threading.Lock()

    def path(self, name):
        return self.work / name

    def read(self, name):
        return read(self.work / name)

    def define(self, name, type_, term, *modules):
        text = read(self.imports)
        text += "".join(f"from Build.{m} use value as {m}\n" for m in modules)
        text += f"abbrev pub value : {type_}\nvalue = " + term.replace("\n", "") + "\n"
        write(self.work / f"src/{name}.antt", text)
        with self.lock:
            lib = self.work / "src/Lib.antt"
            if f"pub mod {name}" not in read(lib).splitlines():
                with lib.open("a") as file:
                    file.write(f"pub mod {name}\n")

    def evaluate(self, name, type_, term, *modules, room=None):
        if self.path(name).exists():
            return
        self.define(f"Step{name}", type_, term, *modules)
        room = ["--process-memory", room] if room else []
        with open(self.path(f"{name}.out"), "wb") as out, open(self.path(f"{name}.log"), "wb") as log:
            code, _ = run([self.antt, "nf", "--whole", *LIMITS, *MEMORY, *room, f"src/Step{name}.antt", "value"],
                          cwd=self.work, env=self.env, stdout=out, stderr=log, label=name, check=False)
        if code:
            raise Failure(f"{name}: antt ended with {code}\n" + self.read(f"{name}.log")[-4000:])
        failed = re.match(r"record \{failures = [^[][^;]*", self.read(f"{name}.out")[:100000])
        if failed:
            raise Failure(f"{name}: {failed[0]}")
        self.path(f"{name}.out").rename(self.path(name))

    def step(self, name, type_, term, *modules, room=None):
        self.evaluate(name, type_, term, *modules, room=room)
        if not (self.work / f"src/{name}.antt").exists():
            value = re.sub(r" \{s = [^{}\n]*\}", "", self.read(name))
            if type_ in ("Parsed", "Part", "Named"):
                value = with_strings(value)
            self.define(name, type_, value, *modules)

    def each(self, function, calls):
        """A call that fails is made again, by half as many jobs with twice the memory, and at last alone."""
        jobs, room = self.jobs, 4
        calls = list(calls)
        while jobs > 1 and calls:
            failed = []
            with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
                futures = {pool.submit(function, call, f"{room}GiB"): call for call in calls}
                for future in concurrent.futures.as_completed(futures):
                    if future.exception():
                        print(f"again: {futures[future]}: {future.exception()}", file=sys.stderr)
                        failed.append(futures[future])
            calls, jobs, room = failed, jobs // 2, room * 2
        for call in calls:
            function(call, None)


def listing(terms):
    return "".join(f"{term} ∷ " for term in terms) + "[]"


def texts(words):
    return "".join(f'text "{word}" ∷ ' for word in words) + "[]"


SPELLED = {str(code): chr(code) for code in range(32, 127)}
SPELLED.update({"10": "\\n", "34": '\\"', "92": "\\\\"})


def with_strings(value):
    """Writes "104 ∷ 105 ∷" as 'text "hi" ++', which antt checks and loads several times faster."""
    out, held, held_text, spelled_run, last = [], None, "", "", ""

    def flush():
        nonlocal spelled_run
        if spelled_run:
            out.append(f'text "{spelled_run}" ++ ')
        spelled_run = ""
    for record in value.split(" "):
        if held is not None and record == "∷":
            spelled_run += SPELLED[held]
            held, last = None, record
            continue
        if held is not None:
            flush()
            out.append(f"{held} ")
            held = None
        word = record.lstrip("(")
        starts = len(word) < len(record)
        if word in SPELLED and (starts or last in ("∷", "=")):
            if starts:
                flush()
                out.append(record[:len(record) - len(word)])
            held = word
        else:
            flush()
            out.append(f"{record} ")
        last = record
    return "".join(out)


def bytes_term(data):
    rows = ("[ " + ", ".join(map(str, data[at:at + 64])) + " ]," for at in range(0, len(data), 64))
    return "joined [ " + "".join(rows) + " ]"


def pieces(project, crate, root):
    """A crate's files, each with its module's path. A huge line is cut between constants."""
    (project.work / "pieces").mkdir(exist_ok=True)
    count = 0
    for file in files_below(root.parent, ".rt"):
        module = "" if file == root.name else file[:-len(".rt")]
        count += 1
        number, parts = 0, [[]]
        data = (root.parent / file).read_bytes().split(b"\n")
        if data[-1] == b"":
            data.pop()
        for line in data:
            while len(line) > 40000:
                at = line.find(b"; pub const ")
                if at < 0:
                    break
                parts[-1].append(line[:at + 1])
                parts.append([])
                line = line[at + 2:]
            parts[-1].append(line)
        for number, part in enumerate(parts, 1):
            name = f"pieces/{crate}.{count}.{number}"
            project.path(name).write_bytes(b"".join(l + b"\n" for l in part))
            yield name, module.replace("/", " ").split()


def stage0(project, manifest, settings):
    """manifest: (name, root file, dependencies), the first core and the last the one with main."""
    p = project
    lists = []
    for crate, root, _ in manifest:
        batch, size = 100, 0
        current = [f"Syntax{batch}_{crate}", []]
        lists.append(current)
        for piece, module in pieces(p, crate, root):
            if size >= 30000:
                batch, size = batch + 1, 0
                current = [f"Syntax{batch}_{crate}", []]
                lists.append(current)
            size += p.path(piece).stat().st_size
            current[1].append((piece, module))
    lists = dict(lists)

    def parse(name, room):
        sources = "".join(f"({texts(module)}, {bytes_term(p.path(piece).read_bytes())}),\n"
                          for piece, module in lists[name])
        p.step(name, "Parsed", f"parse_pieces [ {sources} ]", room=room)
        with open(p.path(f"{name}.log"), "wb") as log:
            run([p.antt, "check", *LIMITS, f"src/{name}.antt"], cwd=p.work, env=p.env, stdout=log, stderr=log,
                label=f"check {name}")
    print(f"syntax: {len(lists)} batches", file=sys.stderr, flush=True)
    p.each(parse, sorted(lists))

    limits, effort = settings
    every, items, crates = "(λ _. no_item)", f"(no_items {limits} {effort})", []
    for crate, _, dependencies in manifest:
        print(f"names: {crate}", file=sys.stderr, flush=True)
        syntax = sorted(n for n in lists if re.fullmatch(rf"Syntax..._{re.escape(crate)}", n))
        parts = []
        head = (f'{items} (record {{ name = text "{crate}"; dependencies = {texts(dependencies)}; files = [] }})\n'
                f"    (files_of ({listing(syntax)}))")
        own = sorted((p.work / "pieces").glob(f"{crate}.*"))
        if any(b"macro_rules!" in f.read_bytes() for f in own):
            while True:
                name = f"Part{len(parts) + 1}_{crate}"
                p.step(name, "Part", f"read_part 600 {head} ({listing(parts)})", *syntax, *parts, *crates)
                parts.append(name)
                if p.read(name).startswith("record {failures = []; unread = none"):
                    break
        if sum(f.stat().st_size for f in own) < 400000:
            p.step(f"Crate_{crate}", "Named", f"name_crate {head} ({listing(parts)})", *syntax, *parts, *crates)
        else:
            p.step(f"Imported_{crate}", "Named", f"import_crate {head} ({listing(parts)})", *syntax, *parts, *crates)
            p.step(f"Crate_{crate}", "Named", f"finish_crate {items} Imported_{crate}", f"Imported_{crate}", *crates)
        crates.append(f"Crate_{crate}")
        every = f"(then_named {every} Crate_{crate})"
        items = f"(items_of {every} Crate_{crate})"
    p.define("Every", "Items", items, *crates)

    p.evaluate("Ends", "List ℕ", "batch_ends 6000 Every", "Every")
    cuts = [0] + [int(n) for n in re.findall(r"[0-9]+", p.read("Ends"))]
    print(f"MIR: {len(cuts) - 1} batches", file=sys.stderr, flush=True)
    below, starts = {}, {}
    for crate, _, dependencies in manifest:
        wanted = {crates[0], f"Crate_{crate}"}
        for dependency in dependencies:
            wanted.update(below[dependency])
        every, below[crate] = "(λ _. no_item)", []
        for it in crates:
            if it in wanted:
                every = f"(then_named {every} {it})"
                below[crate].append(it)
        p.define(f"Seen_{crate}", "Items", f"items_of {every} Crate_{crate}", *below[crate])
        head = p.path(f"Crate_{crate}").open("rb").read(200).decode(errors="ignore").split("\n")[0]
        match = re.match(r"[^=]*= \[\]; count = ([0-9]+)", head)
        if match:
            starts[int(match[1])] = crate
    translations, crate = [], None
    for low, high in zip(cuts, cuts[1:]):
        crate = starts.get(low, crate)
        translations.append((low, high, crate))

    def translate(call, room):
        low, high, crate = call
        p.step(f"Mir{low}", "Translated", f"translate_batch Seen_{crate} {low} {high}", f"Seen_{crate}", room=room)
    p.each(translate, translations)

    mir = sorted((p.work / "src").glob("Mir*.antt"))
    skipped = []
    for file in mir:
        for found in re.findall(r"skipped = [^[\n][^;\n]*", read(file)):
            for line in re.sub(r"\(([0-9]+),", r"\n\1", found).split("\n"):
                words = line.split()
                if not words or not words[0].isdigit():
                    continue
                path = ""
                for at in range(1, len(words) - 1, 2):
                    if words[at] == "[],":
                        break
                    path += chr(int(words[at]))
                quoted = line.split('"')
                skipped.append(f"skipped {words[0]} {path}: {quoted[1] if len(quoted) > 1 else 'out of fuel'}")
    write(p.path("skipped"), "".join(f"{s}\n" for s in skipped))

    def search(low, high):
        middle = (low + high) // 2
        if low == middle:
            return f"Mir{cuts[middle]}"
        return f"(elim (id < {cuts[middle]}) [ true ↦ {search(low, middle)} | false ↦ {search(middle, high)} ])"
    p.step("BuiltIn", "List (List ℕ × ℕ)", "built_in_traits Every", "Every")
    p.step("Definers", "List (ℕ × ℕ)", "definers Every", "Every")
    p.evaluate("Main", "ℕ", "main_id Every", "Every")
    p.define("Whole", "Source",
             f"program_of {limits} BuiltIn Definers {p.read('Main').strip()} (λ id. {search(0, len(cuts) - 1)})",
             "BuiltIn", "Definers", *(f"Mir{c}" for c in cuts[:-1]))
    statics = [s for f in mir for s in re.findall(r"of_static record \{id = ([0-9]*)", read(f))]
    write(p.path("statics"), "".join(f"{s}\n" for s in shuffled(statics)))


def shuffled(ids):
    """The ids go in a search tree, which has to be given them out of order."""
    rows = [f"{(n * 7919) % 10007} {it}" for n, it in enumerate(ids, 1)]
    return [row.split()[1] for row in sorted(rows, key=lambda r: (int(r.split()[0]), r))]


def lay_out(items, batch, batch_bytes, page, write_entries):
    """assemble.sh's awk, and each segment's start rounded up to PAGE, which macOS's loader needs."""
    lines = collections.defaultdict(list)
    size = collections.defaultdict(int)
    pointers = 0

    def slot(bytes_, align):
        return max(16, (bytes_ + align + 14) // 16 * 16)
    for line in items:
        words = line.split()
        section = "code" if words[0] == "stub" else words[0]
        lines[section].append(line)
        size[section] += slot(int(words[2]), int(words[3]))
        pointers += 24 * int(words[4])

    def pages(n):
        return (n // 4096 + 1) * 4096
    rodata = 4096 + pages(pointers)

    def round_up(section, start):
        end = start + pages(size[section])
        if end % page:
            size[section] = (end + page - 1) // page * page - start - 4096
        return start + pages(size[section])
    text = round_up("constant", rodata)
    data = round_up("code", text)
    bss = data + pages(size["data"])
    local = bss + pages(size["zeros"]) + 4096

    made, key, items_at, offsets = [], {}, {}, {}

    def entries(low, high):
        if low > high:
            return "no_entries"
        middle = (low + high) // 2
        return (f"(entry {entries(low, middle - 1)} {key[middle]} (at ({items_at[middle]}) {offsets[middle]}) "
                f"{entries(middle + 1, high)})")

    def batches(low, high):
        if low == high:
            return made[low - 1][2]
        middle = (low + high + 1) // 2
        return f"(split {batches(low, middle - 1)} {made[middle - 1][0]} {made[middle - 1][1]} {batches(middle, high)})"

    def lay(section, cursor):
        low, i = len(made) + 1, 0
        while i < len(lines[section]) or len(made) + 1 <= low:
            start, count, n = cursor, 0, 0
            while n < batch and cursor - start < batch_bytes and i < len(lines[section]):
                words = lines[section][i].split(" ", 5)
                n += 1
                align = int(words[3])
                key[n] = words[1]
                offsets[n] = (cursor + align - 1) // align * align
                items_at[n] = words[5]
                cursor += slot(int(words[2]), align)
                count += 24 * int(words[4])
                i += 1
            write_entries(len(made) + 1, entries(1, n))
            made.append((key.get(1, ""), start,
                         f"(batch (record {{ start = {start}; end = {cursor}; pointers = {count}; "
                         f"entries = λ _. Entries{len(made) + 1} }}))"))
        return batches(low, len(made))
    hints = (f"record {{ sizes = record {{ pointers = {pointers}; rodata = {size['constant']}; "
             f"text = {size['code']}; variables = {size['data']}; bss = {size['zeros']}; locals = {size['local']} }};")
    hints += f" rodata = {lay('constant', rodata)}; text = {lay('code', text)};"
    hints += f" variables = {lay('data', data)}; bss = {lay('zeros', bss)}; locals = {lay('local', local)} }}\n"
    return hints


def assemble(project, page):
    p = project
    for pattern in ("_*", "Survey*", "Entries*", "Piece*", "Count", "src/StepSurvey*", "src/StepPiece*",
                    "src/StepEntries*", "src/Entries*"):
        for file in p.work.glob(pattern):
            file.unlink()
    lib = p.work / "src/Lib.antt"
    write(lib, "".join(l for l in read(lib).splitlines(True) if not re.search("Survey|Piece|Entries|Compiled", l)))

    def survey(name, term, *modules, room=None):
        p.evaluate(name, "List String", term, *modules, room=room)
        found = re.findall(r'(?:needs|code|stub|missing|constant|data|zeros|local) [^"\n]*[^" \n]',
                           p.read(name).replace(";", "\n"))
        write(p.path(f"{name}.lines"), "".join(f"{f}\n" for f in found))
    survey("SurveyRuntime", "survey_runtime")
    survey("SurveyMain", "first_need Whole", "Whole")
    statics = p.read("statics").split()
    write(p.path("SurveyStatics.lines"), "".join(f"needs static_item {s}\n" for s in statics))

    def survey_batch(batch, room):
        survey(f"Survey{batch}", "survey Whole [ " + ",".join(p.read(batch).splitlines()) + " ]", "Whole", room=room)

    seen, turn = set(), 1000
    while True:
        needs = {l[len("needs "):] for f in p.work.glob("Survey*.lines") for l in read(f).splitlines()
                 if l.startswith("needs ")}
        new = sorted(needs - seen)
        if not new:
            break
        print(f"survey: {len(new)} items", file=sys.stderr, flush=True)
        seen.update(new)
        per = max(40, min(300, (len(new) + p.jobs - 1) // p.jobs))
        names = []
        for number, at in enumerate(range(0, len(new), per)):
            names.append(f"_{turn}_{number:04}")
            write(p.path(names[-1]), "".join(f"{n}\n" for n in new[at:at + per]))
        p.each(survey_batch, names)
        turn += 1

    rows = {l for f in p.work.glob("Survey*.lines") for l in read(f).splitlines() if not l.startswith("needs")}
    items = sorted(sorted(rows, key=str.encode), key=lambda l: int(l.split()[1]))
    write(p.path("items"), "".join(f"{i}\n" for i in items))
    missing = [i.split(" ", 5)[5] for i in items if i.startswith("missing")]
    if missing:
        raise Failure("the program needs, and has no MIR or layout for, " + "; ".join(missing[:20]))
    hashes = [i.split()[1] for i in items]
    if len(hashes) != len(set(hashes)):
        raise Failure("two items have one hash")
    stubs = [i.split(" ", 5)[5] for i in items if i.startswith("stub")]
    write(p.path("stubs"), "".join(f"{s}\n" for s in stubs))
    print(f"{len(stubs)} functions aren't compiled", file=sys.stderr)

    hints = lay_out(items, 300, 300000, page, lambda n, text: write(p.path(f"Entries{n}"), text + "\n"))
    write(p.path("Layout"), hints)
    modules = sorted(f.name for f in p.work.glob("Entries*"))
    for module in modules:
        p.define(module, "Entries", p.read(module))
    p.define("Layout", "Hints", hints, *modules)
    listed = shuffled([i.split(" static_item ")[1].split()[0] for i in items
                       if " static_item " in i and not i.endswith(" static_item 2001")])
    p.define("Statics", "List ℕ", listing(statics or listed) + "\n")

    p.evaluate("Count", "ℕ", "piece_count Layout", "Layout")
    count = int(p.read("Count").strip())
    print(f"code: {count} pieces", file=sys.stderr, flush=True)

    def piece(index, room):
        name = f"Piece{index}"
        p.evaluate(name, "Option (List ℕ)", f"piece Whole Statics Layout {index}", "Whole", "Statics", "Layout",
                   room=room)
        if not re.fullmatch(r"some (\[\]|\(([0-9]+ ∷ )+\[\]\))", p.read(name).rstrip("\n")):
            p.path(name).unlink()
            raise Failure(f"piece {index} has no value")
    p.each(piece, range(count))
    executable = b"".join(int(n).to_bytes(8, "little") for i in range(count)
                          for n in re.findall(r"[0-9]+", p.read(f"Piece{i}")))
    stub_ids = re.findall(r"^function_item \(callee ([0-9]+) ", "".join(f"{s}\n" for s in stubs), re.M)
    return executable, stub_ids


def check_left_out(project, rattle, stub_ids):
    """The lists of what may be left out, as stage0.sh checks them."""
    p = project
    p.evaluate("Uncompiled", "List (List ℕ)", f"paths_of Every ({listing(stub_ids)})", "Every")
    uncompiled = set()
    for row in p.read("Uncompiled").replace("\n", "").split("]"):
        path = "".join(chr(int(w)) for w in (re.sub(r"^\(*", "", w) for w in row.split()) if w.isdigit())
        if path:
            uncompiled.add(path)
    write(p.path("uncompiled"), "".join(f"{u}\n" for u in sorted(uncompiled)))
    skipped = [l.split(" ", 2)[2] for l in p.read("skipped").splitlines()]
    skipped = [s for s in skipped if s.endswith(": its header is refused")
               or not re.search(r"::_*[a-z][A-Za-z0-9_]*: ", s)]
    missing = []
    for kind, have in (("skipped", skipped), ("uncompiled", sorted(uncompiled))):
        listed = collections.Counter(read(rattle / "bootstrap" / kind).splitlines())
        missing += [f"{kind} lacks {line}" for line in sorted((collections.Counter(have) - listed).elements())]
    if missing:
        raise Failure("\n".join(missing))


# ---- The Mach-O

def with_symbols(image):
    """The mini backend writes no symbol table, and the native writer translates system calls only inside
    function symbols: one up to the entry and one from it, over the whole code section."""
    image = bytearray(image)
    entry = struct.unpack_from("<Q", image, 24)[0]
    sections_at = struct.unpack_from("<Q", image, 40)[0]
    count = struct.unpack_from("<H", image, 60)[0]
    sections = bytes(image[sections_at:sections_at + 64 * count])
    text = next(i for i in range(1, count) if struct.unpack_from("<IQ", sections, 64 * i + 4) == (1, 6))
    start, _, size = struct.unpack_from("<QQQ", sections, 64 * text + 16)
    ranges = [(a, b) for a, b in ((start, entry), (entry, start + size)) if b > a]
    image += bytes(-len(image) % 8)
    table_at = len(image)
    image += bytes(24)
    for low, high in ranges:
        image += struct.pack("<IBBHQQ", 0, 0x12, 0, text, low, high - low)
    symbols = struct.pack("<IIQQQQIIQQ", 0, 2, 0, 0, table_at, len(image) - table_at, 0, 1, 8, 24)
    new_at = len(image)
    image += sections + symbols
    struct.pack_into("<Q", image, 40, new_at)
    struct.pack_into("<H", image, 60, count + 1)
    return bytes(image)


def build_writer(tree, work):
    """macos/native/build.sh, without its kit."""
    writer = work / "writer/rattle-native"
    if writer.exists():
        return writer
    writer.parent.mkdir(exist_ok=True)
    native, runtime = tree / "macos/native", tree / "rattle/compiler/backend/aarch64/macos"
    env = dict(os.environ, MACOSX_DEPLOYMENT_TARGET="26.0")
    run(["xcrun", "clang", "-arch", "arm64", "-O1",
         "-Wl,-no_adhoc_codesign,-no_fixup_chains,-headerpad,0x200,-x",
         "-Wl,-segprot,__RRO,r,r,-segprot,__RTEXT,rx,rx,-segprot,__RDATA,rw,rw",
         runtime / "shim.c", runtime / "gate.s", native / "runtime.s", "-o", writer.parent / "runtime"], env=env)
    run(["xcrun", "clang", "-arch", "arm64", "-O2", "-Wall", "-Wextra", "-Werror", "-Xlinker", "-sectcreate",
         "-Xlinker", "__TEXT", "-Xlinker", "__rtemplate", "-Xlinker", writer.parent / "runtime",
         native / "main.c", "-o", writer], env=env)
    return writer


# ---- The whole run

def report(work, began):
    elapsed = time.monotonic() - began
    print(f"\nwall {elapsed:.0f} s, CPU of the processes {sum(j[3] for j in JOBS_LOG):.0f} s")
    events = sorted([(j[1], j[4]) for j in JOBS_LOG] + [(j[2], -j[4]) for j in JOBS_LOG])
    total = peak = 0
    for _, change in events:
        total += change
        peak = max(peak, total)
    print(f"largest process {max(j[4] for j in JOBS_LOG) / 2**30:.2f} GiB, "
          f"sum of the peaks of those running together at most {peak / 2**30:.2f} GiB")
    for job in sorted(JOBS_LOG, key=lambda j: j[1] - j[2])[:8]:
        print(f"  {job[0]}: {job[2] - job[1]:.1f} s, {job[4] / 2**30:.2f} GiB")
    disk = sum(os.lstat(os.path.join(p, f)).st_blocks * 512 for p, _, files in os.walk(work) for f in files)
    print(f"disk in WORK {disk / 2**30:.2f} GiB")
    print("executables that the script started:")
    for path, count in STARTED.items():
        print(f"  {count:6} {path}")
    print("executables seen below the script, in samples of the running processes:")
    for path in sorted(SEEN):
        print(f"  {path}")
    foreign = [p for p in SEEN | set(STARTED) if "rattle" in os.path.basename(p) and not p.startswith(f"{work}/")]
    if foreign:
        raise Failure("a Rattle tool from outside WORK ran: " + ", ".join(foreign))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("work", type=Path)
    parser.add_argument("--vendor", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--program", type=Path, help="compile core and this file, not the compiler")
    parser.add_argument("--page", type=int, default=16384, help="4096 is Linux's layout, which macOS refuses")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    lacks = missing(work, args.vendor.resolve())
    if lacks:
        raise Failure("missing:\n" + "\n".join(f"  {it}" for it in lacks))
    print("all that the run needs is there", flush=True)
    began = time.monotonic()
    threading.Thread(target=watch, daemon=True).start()
    tree = work / "tree"
    copy_sources(tree)
    antt = build_antt(tree, work, args.vendor.resolve())
    env = dict(os.environ, LC_ALL="C", ANTT_CACHE_DIR=str(work / "antt-cache"))
    rattle = tree / "rattle"
    crates = Crates(rattle)
    if args.program:
        out = work / args.program.stem
        manifest = [("core", crates.root("library/core"), []), ("app", args.program.resolve(), ["core"])]
    else:
        out = work / "stage1"
        generate_sources(antt, rattle, crates, env)
        manifest = [(name_of(c), crates.root(c), [name_of(d) for d in crates.dependencies(c)])
                    for c in crates.closure("compiler/cli/bootstrap")]
    Mounts(rattle).generate()

    stage = rattle / "reference/stage0"
    project = Project(out.with_name(out.name + ".work"), antt, stage / "imports", args.jobs, env)
    named = json.loads(read(rattle / "reference/antt-project.json"))
    named["name"] = "Build"
    mounts = {k: f"{stage}/../{v}" if v[0] in ".m" else v for k, v in named["mounts"].items()}
    mounts.update({"RattleReference": f"{stage}/..", "RattleStage0": str(stage),
                   "RattleMini": str(rattle / "bootstrap/backend"), "RattleMiniProof": str(rattle / "bootstrap/proof"),
                   "RattleMiniA64": str(rattle / "bootstrap/backend-aarch64"),
                   "Rattle.a64_assembler": str(rattle / "build/mounts/a64_assembler")})
    mounts.update({f"Rattle.{n}": str(rattle / "build/mounts" / n) for n in ("link", "linux", "object")})
    named["mounts"] = mounts
    write(project.work / "antt-project.json", json.dumps(named, ensure_ascii=False, indent=2) + "\n")

    try:
        limits = "(record { max_type_depth = DEFAULT_TYPE_DEPTH })"
        effort = ("(record { search_depth = DEFAULT_SEARCH_DEPTH;\n"
                  "  max_macro_depth = DEFAULT_MACRO_DEPTH })")
        stage0(project, manifest, (limits, effort))
        project.imports = rattle / "bootstrap/imports-a64"
        image, stub_ids = assemble(project, args.page)
        project.imports = stage / "imports"
        check_left_out(project, rattle, stub_ids)
        elf = out.with_suffix(".elf")
        elf.write_bytes(with_symbols(image))
        writer = build_writer(tree, work)
        if out.exists():
            out.unlink()
        run([writer, "--compiler-image", elf, "-o", out])
        print(f"{out}: {out.stat().st_size} bytes, sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}")
        if not args.program:
            # program.py imports this file by its name, and has to add to the same records.
            sys.modules["stage1"] = sys.modules[__name__]
            from program import compile_and_run
            compile_and_run(rattle, out, writer, work / "libraries")
        else:
            code, _ = run([out], cwd=work, check=False, label="the result")
            print(f"it starts, and exits with {code}")
    finally:
        report(work, began)


if __name__ == "__main__":
    try:
        main()
    except Failure as failure:
        sys.exit(f"error: {failure}")
