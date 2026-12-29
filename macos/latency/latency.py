#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Time one-line edits of two programs until the edited program has run, on Apple Silicon or ARM64 Linux.

    latency.py RATTLE --library LIBRARY -o report.json

RATTLE is a trusted full compiler for the machine. Every build is unproved. Each program's output has to be
that of rustc's program for the same sources, so a stale or wrong one ends the run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "hosted"), str(MAC / "manifest"), str(MAC / "bootstrap"), str(MAC)]
import foreign
import layout
import native
import sessions
from sessions import cached, cross, require

LIBS = ",".join(cross.LIBRARY)
LEVELS = {"quick": (), "baseline": ("--baseline",)}
IS_MAC = platform.system() == "Darwin"
LIMIT = 900

# Each place has five edits, each of one line and on top of the one before. Every one changes the output.
WORKLOADS = {
    "router": {"dependency": "routes", "libraries": (), "edits": {
        "app": {
            "body": ("map_or(0, |(id, _)| *id) + 1;", "map_or(0, |(id, _)| *id) + 10;"),
            "constant": ("PAGE_SIZE: usize = 3;", "PAGE_SIZE: usize = 2;"),
            "text": ('"Read this first"', '"Read this page before all the others"'),
            "condition": ("if user.name.contains(word) || user.role.contains(word) {",
                          "if user.name.contains(word) {"),
            "closure": ("|a, b| a.name.cmp(&b.name)", "|a, b| b.name.cmp(&a.name)"),
        },
        "dependency": {
            "body": ("wrapping_mul(0x0100_0193)", "wrapping_mul(0x0100_0195)"),
            "constant": ("MOST_PARTS: usize = 6;", "MOST_PARTS: usize = 2;"),
            "text": ('"router/1"', '"a router with a longer name"'),
            "generic": ("key(item) > key(old)", "key(item) < key(old)"),
            "layout": ("pub weight: u16,", "pub weight: u64,"),
        }}},
    "notes": {"dependency": "sqlite", "libraries": ("sqlite3",), "edits": {
        "app": {
            "body": ("text.matches('!').count() as i64;", "text.matches('!').count() as i64 + 1;"),
            "constant": ("MOST_STARS: i64 = 5;", "MOST_STARS: i64 = 3;"),
            "text": ('"notes are open"', '"the notes are open for reading and writing"'),
            "condition": ("if note.is_done { 'x' } else { ' ' }", "if note.is_done { 'x' } else { '-' }"),
            "query": ("ORDER BY stars DESC, id", "ORDER BY stars, id DESC"),
        },
        "dependency": {
            "body": ("from_utf8(bytes.to_vec())", "from_utf8(bytes[..bytes.len().min(12)].to_vec())"),
            "constant": ("MOST_ROWS: usize = 4;", "MOST_ROWS: usize = 3;"),
            "text": ('MISSING: &str = "-";', 'MISSING: &str = "no tags yet";'),
            "generic": ("ROW | DONE => return Ok(rows),", "ROW | DONE => { rows.reverse(); return Ok(rows); }"),
            "layout": ("#[derive(Clone, Copy)]", "#[derive(Clone, Copy)] #[repr(align(32))]"),
        }}},
}
PLACES = ("app", "dependency")


def files(workload):
    """The original text of each crate, by its place."""
    return {"app": (HERE / workload / "main.rs").read_text(),
            "dependency": (HERE / workload / (WORKLOADS[workload]["dependency"] + ".rs")).read_text()}


def states(workload, place):
    """The place's file after each of its five edits."""
    text, found = files(workload)[place], {}
    for name, (old, new) in WORKLOADS[workload]["edits"][place].items():
        require(text.count(old) == 1 and "\n" not in old + new, f"{workload}'s {place} edit {name} isn't one line")
        text = text.replace(old, new)
        found[name] = text
    return found


def reference(workload, work):
    """What rustc's program prints for the original sources and after each edit."""
    about, given = WORKLOADS[workload], (HERE / workload / "input.txt").read_bytes()

    def answer(version):
        place, name, changed = version
        folder = work / f"rustc-{workload}-{place}-{name}"
        folder.mkdir()
        texts = files(workload) | changed
        rustc = ["rustc", "--edition=2024", "-Copt-level=3", "-Coverflow-checks=yes", "-Cpanic=abort",
                 "--out-dir", folder, "-L", folder]
        (folder / "dependency.rs").write_text(texts["dependency"])
        (folder / "app.rs").write_text(texts["app"])
        run([*rustc, "--crate-type=rlib", "--crate-name", about["dependency"], folder / "dependency.rs"], work)
        run([*rustc, "--extern", about["dependency"], *(f"-l{it}" for it in about["libraries"]), folder / "app.rs"],
            work)
        found = run([folder / "app"], work, stdin=None, input=given)
        shutil.rmtree(folder)
        return found

    versions = [("original", "original", {})]
    versions += [(place, name, {place: text}) for place in PLACES for name, text in states(workload, place).items()]
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        answers = dict(zip([it[:2] for it in versions], pool.map(answer, versions)))
    for place in PLACES:
        steps = [answers["original", "original"], *(answers[place, name] for name in about["edits"][place])]
        require(all(a != b for a, b in zip(steps, steps[1:])), f"an edit of {workload}'s {place} changes no output")
    return answers


class Clock:
    """Processor seconds of this process, of the children that it has waited for and of one that still runs."""

    def __init__(self):
        self.running, self.scale = None, 1e-9
        if IS_MAC:
            self.system = ctypes.CDLL(None)
            base = (ctypes.c_uint32 * 2)()
            require(self.system.mach_timebase_info(base) == 0, "no time base")
            self.scale = base[0] / base[1] * 1e-9
            before, ours = self.of(os.getpid()), time.process_time()
            while time.process_time() - ours < 0.2:
                pass
            ratio = (self.of(os.getpid()) - before) / (time.process_time() - ours)
            require(0.9 < ratio < 1.1, f"proc_pid_rusage counts in another unit, by a factor of {ratio}")

    def of(self, pid):
        if not IS_MAC:
            return time.clock_gettime(~pid << 3 | 2)  # The kernel's name of a process's clock, all threads included.
        usage = (ctypes.c_uint64 * 128)()
        require(self.system.proc_pid_rusage(pid, 2, usage) == 0, f"no usage of process {pid}")
        return (usage[2] + usage[3]) * self.scale

    def now(self):
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        total = time.process_time() + children.ru_utime + children.ru_stime
        return total + (self.of(self.running) if self.running else 0)


def run(command, cwd, **options):
    """Its standard output. A failure ends the measurement with what it said."""
    result = subprocess.run([str(it) for it in command], cwd=cwd, capture_output=True, timeout=LIMIT,
                            **({"stdin": subprocess.DEVNULL} | options))
    require(not result.returncode, f"{Path(command[0]).name} {command[1:2]} ended with {result.returncode}: "
            f"{(result.stdout + result.stderr).decode(errors='replace')[-2000:]}")
    return result.stdout


class Tools:
    """The compiler, its library as source and prebuilt, and what turns its output into a Mac program."""

    def __init__(self, compiler, library, work):
        self.compiler, self.library, self.work, self.made = compiler, library, work, 0
        self.clock, self.prefix = Clock(), work / "prefix"
        self.lib = self.prefix / "lib"
        self.lib.mkdir(parents=True)
        (self.prefix / "bin").mkdir()
        shutil.copy(compiler, self.prefix / "bin/rattle-bootstrap")
        start = time.perf_counter()
        for level in LEVELS:
            self.build_library(level, self.lib)
        self.seconds = time.perf_counter() - start
        for name in cross.LIBRARY:
            for new, old in zip(cached.KINDS, ("rti", "rtc", "rto")):
                os.link(self.lib / f"{name}.{old}", self.lib / f"{name}.{new}")
        if IS_MAC:
            run(["/bin/sh", MAC / "native/build.sh", self.prefix], work)
            (work / "translator").mkdir()
            sessions.mir_replay.translator(work / "translator")

    def step(self, step, name, output, *args):
        # `rattle build` uses every processor by default, and the other steps only one.
        run([self.compiler, step, "--threads", os.cpu_count(), "--library-crates", LIBS, "--crate-name", name,
             "--output", output, *args], self.work)

    def compile(self, level, name, root, deps, folder, below):
        """A crate's interfaces and object code. `below` has the folder of every crate that comes before it."""
        inputs = [arg for dep in deps for arg in ("--interface", below[dep] / f"{dep}.rti",
                                                  "--codegen-interface", below[dep] / f"{dep}.rtc")]
        own = folder / name
        self.step("interface", name, f"{own}.rti", "--codegen-output", f"{own}.rtc", *inputs, root)
        if level == "baseline":
            self.step("object", name, f"{own}.rto", "--baseline", *inputs, root)
        else:
            self.step("bodies", name, f"{own}.rtb", "--export-output", f"{own}.rtg", *inputs, root)
            self.step("object", name, f"{own}.rts", f"{own}.rtb",
                      *(place / f"{dep}.rtg" for dep, place in below.items()))

    def build_library(self, level, folder):
        below = {}
        for name, deps in cross.LIBRARY.items():
            self.compile(level, name, self.library / name / "src/lib.rt", deps, folder, below)
            below[name] = folder

    def fresh(self):
        self.made += 1
        return self.work / f"program-{self.made}"

    def runnable(self, elf):
        """The compiler's program on Linux, and the signed one that the kit's linker makes of it on a Mac."""
        if not IS_MAC:
            return elf
        # A session moves a function that has outgrown its place, and the linker wants them in order.
        ordered, output = self.work / "ordered.elf", self.fresh()
        ordered.write_bytes(sessions.in_order(elf.read_bytes()))
        run([self.prefix / "bin/rattle-native", "--image", ordered, "-o", output], self.work)
        return output


class Project:
    """A copy of a workload. An edit replaces a file by a rename."""

    def __init__(self, workload, work):
        self.workload, self.dependency = workload, WORKLOADS[workload]["dependency"]
        self.folder = work / workload
        self.original = files(workload)
        self.paths = {"app": self.folder / "app/main.rs", "dependency": self.folder / self.dependency / "lib.rs"}
        for path in self.paths.values():
            path.parent.mkdir(parents=True)
        self.manifest = self.folder / "app.crates"
        below = self.dependency
        self.manifest.write_text(f"{below} {below}/lib.rs std\napp app/main.rs std {below}\n")
        self.reset()

    def save(self, place, text):
        """Write the new text beside the file. The rename that comes later is the edit."""
        new = self.folder / "saved"
        new.write_text(text)
        return lambda: os.replace(new, self.paths[place])

    def reset(self):
        for place, text in self.original.items():
            self.save(place, text)()

    def crates(self):
        return [(self.dependency, self.paths["dependency"], ["core", "std"]),
                ("app", self.paths["app"], ["core", "std", self.dependency])]


class Whole:
    """`rattle build` in a new process each time, which keeps nothing."""

    def __init__(self, tools, project, library, level):
        self.tools, self.project, self.level = tools, project, level
        root = {"source": lambda it: tools.library / it / "src/lib.rt",
                "prebuilt": lambda it: tools.lib / f"{it}.rti"}[library]
        listed = [(name, root(name), deps) for name, deps in cross.LIBRARY.items()] + project.crates()
        self.crates = [f"{name}=" + ",".join([str(path), *deps]) for name, path, deps in listed]
        self.folder = Path(tempfile.mkdtemp(dir=tools.work))
        self.output = self.folder / "app"

    def command(self, *options):
        return [self.tools.compiler, "build", "--unproved", *options, *LEVELS[self.level], "--library-crates", LIBS,
                "--crate-name", "app", "--output", self.output, *self.crates]

    def start(self):
        """Nothing to prepare."""

    def build(self, place):
        self.output.unlink(missing_ok=True)
        run(self.command(), self.tools.work)
        return self.output

    def link(self, elf):
        return self.tools.runnable(elf)

    def end(self):
        """Nothing to stop."""


class Session(Whole):
    """`rattle build --incremental`, one process that stays and patches its last program."""

    def start(self):
        self.errors = (self.folder / "errors").open("w+b")
        self.process = subprocess.Popen([str(it) for it in self.command("--incremental")], cwd=self.tools.work,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors, bufsize=0)
        self.tools.clock.running = self.process.pid
        self.lines, self.is_new = sessions.Lines(self.process.stdout), True

    def build(self, place):
        if not self.is_new:
            self.process.stdin.write(b"\n")
        self.is_new = False
        verdict = self.lines.next(LIMIT)
        self.errors.seek(0)
        require(verdict == "ok", f"the session said {verdict}: {self.errors.read()[-2000:].decode()}")
        return self.output

    def end(self):
        self.tools.clock.running = None
        self.process.stdin.close()
        try:
            require(self.process.wait(60) == 0, "the session didn't end well")
        finally:
            self.process.kill()
            self.process.wait()
            self.process.stdout.close()
            self.errors.close()


class Cached:
    """`macos/bootstrap/build.py --cache`, which starts a new compiler for each crate that has changed."""

    def __init__(self, tools, project):
        self.tools, self.project, self.cache = tools, project, None

    def start(self):
        self.cache = Path(tempfile.mkdtemp(dir=self.tools.work, prefix="cache"))

    def build(self, place):
        output = self.tools.fresh()
        run([sys.executable, "-B", MAC / "bootstrap/build.py", self.tools.prefix, self.project.manifest,
             "--cache", self.cache, "-o", output], self.tools.work)
        return output

    def link(self, program):
        return program  # The driver has linked it.

    def end(self):
        shutil.rmtree(self.cache)


class Steps:
    """The compiler's steps by hand, for a program that calls C, which `rattle build` refuses."""

    def __init__(self, tools, project, library, level, keeps):
        self.tools, self.project, self.library, self.level, self.keeps = tools, project, library, level, keeps
        self.own = Path(tempfile.mkdtemp(dir=tools.work))
        self.lib = Path(tempfile.mkdtemp(dir=tools.work)) if library == "source" else tools.lib

    def start(self):
        for path in self.own.iterdir():
            path.unlink()

    def build(self, place):
        if not self.keeps:
            self.start()
        if self.library == "source":
            self.tools.build_library(self.level, self.lib)
        kind = {"quick": "rts", "baseline": "rto"}[self.level]
        below = dict.fromkeys(cross.LIBRARY, self.lib)
        for name, root, deps in self.project.crates():
            # An edit of the app leaves the crate below it as it is.
            if name == "app" or place != "app" or not (self.own / f"{name}.{kind}").exists():
                self.tools.compile(self.level, name, root, deps, self.own, below)
            below[name] = self.own
        return [folder / f"{name}.{kind}" for name, folder in below.items()]

    def link(self, objects):
        self.tools.step("imports", "app", self.own / "imports.new", *objects)
        output, imports = self.tools.fresh(), self.own / "imports.o"
        is_same = imports.exists() and imports.read_bytes() == (self.own / "imports.new").read_bytes()
        os.replace(self.own / "imports.new", imports)
        libraries = [f"-l{it}" for it in WORKLOADS[self.project.workload]["libraries"]]
        if IS_MAC:
            return self.join(objects, imports, libraries, output)
        if not is_same:
            run(["cc", imports, *libraries, "-pthread", "-pie", "-o", self.own / "image"], self.tools.work)
        self.tools.step("link", "app", output, "--unproved", "--image", self.own / "image", *objects)
        return output

    def join(self, objects, imports, libraries, output):
        """What macos/manifest/manifest_build.py does after its compiler, for a program with imports only."""
        body, jumps, exports = foreign.table(imports.read_bytes())
        declared = foreign.declarations([path.read_text() for path in self.project.paths.values()])
        for name in jumps.keys() - layout.LIBC:
            require(foreign.veneer(name, declared[name]) is None, f"{name} needs its arguments moved")
        require(not exports, "unexpected exports")
        with tempfile.TemporaryDirectory(dir=self.tools.work) as folder:
            work = Path(folder)
            (work / "descriptor").write_bytes(layout.descriptor(body))
            self.tools.step("link", "app", work / "joined", "--unproved", "--image", work / "descriptor", *objects)
            fixed, program = foreign.joined((work / "joined").read_bytes(), body, exports)
            (work / "program.elf").write_bytes(program)
            run([self.tools.work / "translator/translator", work / "program.elf", work / "program.s"], work)
            made = native.link(work, work / "program.s", layout.bridge(fixed, jumps, None, exports), None, "apple",
                               libraries)
            os.replace(made, output)
        return output

    def end(self):
        """Nothing to stop."""


def check(program, answer, expected, before, libraries, tools):
    """Refuse any other output than rustc's, and a file that the system wouldn't start on its own."""
    require(answer != before, "the program is still the one from before the edit")
    require(answer == expected, f"it prints {answer[:2000]!r}, and rustc's program {expected[:2000]!r}")
    data = program.read_bytes()
    if IS_MAC:
        run(["/usr/bin/codesign", "--verify", "--strict", program], tools.work)
        linked = run(["xcrun", "otool", "-L", program], tools.work)
    else:
        require(data[:4] == b"\x7fELF" and data[18:20] == b"\xb7\0", "not an ARM64 ELF")
        linked = run(["readelf", "-d", program], tools.work)
    for name in libraries:
        require(f"lib{name}".encode() in linked, f"the program doesn't load lib{name}")
    return len(data)


def measure(tools, way, project, place, name, text, answers, before):
    """One edit, from the rename until the program's output has ended."""
    given = (HERE / project.workload / "input.txt").read_bytes()
    edit = project.save(place, text) if text is not None else lambda: None
    clock = tools.clock
    cpu, start = clock.now(), time.perf_counter()
    edit()
    built = way.build(place)
    compiled = time.perf_counter()
    program = way.link(built)
    linked = time.perf_counter()
    answer = run([program], tools.work, stdin=None, input=given)
    end = time.perf_counter()
    cpu = clock.now() - cpu
    size = check(program, answer, answers[(place, name) if text is not None else ("original", "original")], before,
                 WORKLOADS[project.workload]["libraries"], tools)
    if program.parent == tools.work:
        program.unlink()
    return answer, {"place": place, "edit": name, "wall": end - start, "cpu": cpu, "build": compiled - start,
                    "link": linked - compiled, "run": end - linked, "bytes": size}


def series(tools, way, project, places, answers, rounds):
    """The first build, and then each place's five edits, all in the same order in every round."""
    rows = []
    for turn in range(rounds):
        project.reset()
        cpu, start = tools.clock.now(), time.perf_counter()
        way.start()
        started = time.perf_counter() - start, tools.clock.now() - cpu
        answer, row = measure(tools, way, project, "app", "none", None, answers, None)
        # A session's first build begins when the process starts.
        row |= {"place": "first", "wall": row["wall"] + started[0], "cpu": row["cpu"] + started[1], "round": turn}
        rows.append(row)
        try:
            for place in places:
                before = answers["original", "original"]
                for name, text in states(project.workload, place).items():
                    before, row = measure(tools, way, project, place, name, text, answers, before)
                    rows.append(row | {"round": turn})
                project.reset()
                if place != places[-1]:
                    # Not timed. The next five edits start from the original again.
                    measure(tools, way, project, place, "none", None, answers, None)
        finally:
            way.end()
    return rows


def refusal(tools, project):
    """What `rattle build --incremental` says of a program that calls C."""
    way = Session(tools, project, "prebuilt", "quick")
    result = subprocess.run([str(it) for it in way.command("--incremental")], cwd=tools.work, capture_output=True,
                            text=True, stdin=subprocess.DEVNULL, timeout=LIMIT)
    require((result.returncode, result.stdout) == (1, "failed\n"), f"a session took a program that calls C: {result}")
    return result.stderr.strip().replace(f"{tools.work}/", "")


def summary(name, rows):
    """A line for each place: the median, the least and the most."""
    lines = []
    for place in ("first", *PLACES):
        chosen = [row for row in rows if row["place"] == place]
        if not chosen:
            continue
        wall = [row["wall"] * 1000 for row in chosen]
        middle = {key: statistics.median(row[key] for row in chosen) * 1000
                  for key in ("cpu", "build", "link", "run")}
        sizes = sorted(row["bytes"] for row in chosen)
        lines.append(f"{name:28} {place:10} {len(chosen):3} {statistics.median(wall):9.1f} {min(wall):9.1f} "
                     f"{max(wall):9.1f} {middle['cpu']:9.1f} {middle['build']:9.1f} {middle['link']:9.1f} "
                     f"{middle['run']:7.1f} {sizes[0]:>9,}-{sizes[-1]:,}")
    return lines


def number(milliseconds):
    return f"{milliseconds:,.{0 if milliseconds >= 100 else 1}f}"


def table(report):
    """The README's table, in milliseconds until the program can start."""
    rows = ["| Configuration | First | Edit in the app | Edit in its dependency | Processor | Run | Bytes |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    for name, found in report["ways"].items():
        cells = []
        for place in ("first", *PLACES):
            ready = [(row["wall"] - row["run"]) * 1000 for row in found if row["place"] == place]
            spread = f" ({number(min(ready))}–{number(max(ready))})" if len(ready) > 1 else ""
            cells.append(f"{number(statistics.median(ready))}{spread}" if ready else "")
        chosen = [row for row in found if row["place"] == "app"]
        cells += [number(statistics.median(row[key] for row in chosen) * 1000) for key in ("cpu", "run")]
        rows.append(f"| {name} | " + " | ".join([*cells, f"{found[0]['bytes']:,}"]) + " |")
    return rows


def ways(tools, router, notes):
    """Each configuration: its name, what builds, where it edits and how often."""
    for level in LEVELS:
        yield f"router cold {level}", Whole(tools, router, "source", level), router, ("app",), 1
    for level in LEVELS:
        yield f"router prebuilt {level}", Whole(tools, router, "prebuilt", level), router, PLACES, None
    yield "router warm cache", Cached(tools, router), router, PLACES, None
    for library in ("source", "prebuilt"):
        for level in LEVELS:
            yield (f"router session {library} {level}", Session(tools, router, library, level), router, PLACES,
                   1 if library == "source" else None)
    for level in LEVELS:
        yield f"notes cold {level}", Steps(tools, notes, "source", level, False), notes, ("app",), 1
    for level in LEVELS:
        yield f"notes prebuilt {level}", Steps(tools, notes, "prebuilt", level, False), notes, PLACES, None
    for level in LEVELS:
        yield f"notes warm {level}", Steps(tools, notes, "prebuilt", level, True), notes, PLACES, None


def machine():
    if IS_MAC:
        name = run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], "/").decode().strip()
        return f"{name}, {os.cpu_count()} processors, macOS {platform.mac_ver()[0]}"
    parts = {line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
             if line.startswith("CPU part")}
    return f"ARM64 CPU part {' '.join(sorted(parts))}, {os.cpu_count()} processors, Linux {platform.release()}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--only", default="", help="only the configurations whose name has this text")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new report")
    args = parser.parse_args()
    require((platform.system(), platform.machine()) in (("Darwin", "arm64"), ("Linux", "aarch64")),
            "use Apple Silicon or ARM64 Linux")
    require(not os.path.lexists(args.output), "choose a new report")
    os.environ.setdefault("RATTLE_MACOS_MIN", "26.0")
    compiler, library = args.compiler.resolve(strict=True), args.library.resolve(strict=True)
    report = {"scope": "unproved builds of two programs, one run of each edit", "proved": False, "machine": machine(),
              "compiler_sha256": sessions.llvm.digest(compiler), "load_before": os.getloadavg()}
    with tempfile.TemporaryDirectory(prefix="rattle-latency-") as folder:
        work = Path(folder).resolve()
        answers = {name: reference(name, work) for name in WORKLOADS}
        print("rustc's programs give 22 answers", flush=True)
        tools = Tools(compiler, library, work)
        print(f"the prebuilt library took {tools.seconds:.1f} s", flush=True)
        router, notes = Project("router", work), Project("notes", work)
        report |= {"library_seconds": tools.seconds, "ways": {}, "loads": {}, "failed": {}}
        report["refused"] = refusal(tools, notes)
        print(f"a session refuses the notes program: {report['refused']}", flush=True)
        print(f"{'ms':28} {'edits in':10} {'n':>3} {'median':>9} {'least':>9} {'most':>9} {'cpu':>9} {'build':>9} "
              f"{'link':>9} {'run':>7} {'bytes':>9}", flush=True)
        for name, way, project, places, rounds in ways(tools, router, notes):
            if args.only in name:
                report["loads"][name] = os.getloadavg()[0]
                try:
                    rows = series(tools, way, project, places, answers[project.workload], rounds or args.rounds)
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    # The others don't depend on it. The report says so, and so does the exit status.
                    report["failed"][name] = str(error)
                    print(f"FAIL {name}: {error}", flush=True)
                    continue
                report["ways"][name] = [{key: round(it, 6) if isinstance(it, float) else it
                                         for key, it in row.items()} for row in rows]
                print("\n".join(summary(name, rows)), flush=True)
    report["load_after"] = os.getloadavg()
    args.output.write_text(json.dumps(report, indent=1) + "\n")
    require(not report["failed"], f"{len(report['failed'])} configurations failed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"latency: {error}")
