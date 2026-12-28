#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run upstream's program tests as native Mac programs, with the baseline generator, Quick and O3.

  suite.py list                      the tests that the BUILD files declare, and those that can't run here
  suite.py run COMPILER OUT          build each test's program in each mode, and run upstream's own check of it
  suite.py collect OUT [RESULTS]     write the results of a finished run
  suite.py check [RESULTS]           compare the results with the BUILD files that they are of and reasons.tsv, and
                                     print the counts
  suite.py peer TARGETS [RESULTS]    compare with the verdicts of punnerud/rattle-mpe, in its targets.tsv

`run` goes on where an earlier one stopped.
"""
import argparse
import atexit
import collections
import concurrent.futures
import csv
import functools
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RATTLE = ROOT / "rattle"
sys.path.insert(0, str(HERE.parent / "levels"))
import levels
from levels import corpus, cross, mir_replay
import declared

RESULTS = HERE / "results"
REASONS = HERE / "reasons.tsv"
MODES = levels.LEVELS
STD = ("core", "os", "access", "heap", "global", "alloc", "std")
TIMEOUT = 180
# The Mac writer writes each byte of an image as text, zeros too, so a large one can fill the disk. In bytes.
LARGEST = 256 << 20
FIELDS = ("test", "outcome", "status", "passed", "stdout_bytes", "stdout_sha256", "stderr_bytes", "stderr", "mach_o",
          "functions", "own_from_baseline", "library_from_baseline", "second_try", "excluded_because")

# Why a test can't run as a native Mac program of this port, from its declaration alone.
X86 = "needs an x86-64 processor"
HOSTED = "libc starts it, and this port has no tool that joins a program to a Mach-O image made from C"
JOINED = "its code is joined to an image with a foreign main, for which this port has no tool either"
CRATE = "a crate's #[test] functions: upstream runs them with a shell script and a second harness for proved tests"
HUGE = "over 2 GiB of code or constants, which the Mac writer would turn into several times as much text"
LIMIT = "macOS refuses the limit that the test sets first"


# The tests


class Suite:
    """What the BUILD files below rattle/tests declare."""

    def __init__(self, rattle=RATTLE):
        self.files, self.tests, self.others = declared.BuildFiles(rattle), {}, collections.Counter()
        self.reading, self.made = threading.Lock(), tempfile.TemporaryDirectory(prefix="rattle-suite-made-")
        atexit.register(self.made.cleanup)
        for path in sorted((self.files.root / "tests").rglob("BUILD.bazel")):
            package = path.parent.relative_to(self.files.root).as_posix()
            for name, rule in self.files.read(package).items():
                if rule["kind"] == "_run_test":
                    self.add(package, name, rule)
                elif rule["kind"] == "rattle_test":
                    self.tests[identity(package, name)] = {"rule": rule, "package": package, "excluded": CRATE}
                elif rule["kind"].endswith("_test"):
                    self.others[rule["kind"].lstrip("_")] += 1

    def add(self, package, name, rule):
        program = rule["program"].lstrip(":")
        base = self.base(self.files.packages[package], program)
        row = self.tests.setdefault(identity(package, base), {"package": package, "declared": []})
        row["declared"].append(name)
        if program == base:
            binary = self.files.packages[package][program]
            row |= {"rule": rule, "name": base, "excluded": excluded(binary), "modes": modes(binary)}

    @staticmethod
    def base(rules, program):
        """`program_test` also makes NAME.baseline and, with `optimize_too`, both NAME.o3 and NAME.o3_crates."""
        for suffix, other in ((".baseline", ""), (".o3_crates", ".o3"), (".o3", ".o3_crates")):
            name = program.removesuffix(suffix)
            if name != program and name in rules and name + other in rules:
                return name
        return program

    def crate(self, package, name):
        """One crate, and the crates that it names."""
        # The reader isn't made for threads: others see a package as soon as it begins to read it, still empty.
        with self.reading:
            rule = self.files.read(package)[name]
        deps = [resolve(package, it) for it in rule.get("deps") or []]
        if rule["kind"] == "rattle_binary" or rule.get("uses_core", True):
            deps.insert(0, ("library/core", "core"))
        words = ["--crate-name", crate_name(name)]
        if package == f"library/{name}":
            words += ["--library-crates", name]
        for feature in rule.get("crate_features", ()):
            words += ["--feature", f"{crate_name(name)}/{feature}"]
        if not rule.get("debug_assertions", True):
            words += ["--no-debug-assertions", crate_name(name)]
        if rule.get("crate_edition"):
            words += ["--edition", f"{crate_name(name)}/{rule['crate_edition']}"]
        for variable, value in rule.get("crate_env", {}).items():
            words += ["--env", f"{crate_name(name)}/{variable}={value}"]
        sizes = [word for it in ("stack_size", "table_space") if rule.get(it)
                 for word in ("--" + it.replace("_", "-"), str(rule[it]))]
        return SimpleNamespace(key=(package, name), root=self.root(package, rule), deps=list(dict.fromkeys(deps)),
                               words=words, sizes=sizes)

    def root(self, package, rule):
        if "root" in rule:
            return f"{package}/{rule['root']}"
        stem = "src/main" if rule["kind"] == "rattle_binary" else "src/lib"
        found, = [f"{package}/{stem}{it}" for it in (".rs", ".rt")
                  if (self.files.root / package / f"{stem}{it}").exists()]
        return found

    def below(self, crate):
        """Every crate that this one is made of, apart from itself, dependencies first."""
        found = {}
        for dep in crate.deps:
            made = self.crate(*dep)
            found |= {it.key: it for it in self.below(made)} | {made.key: made}
        return list(found.values())

    def fixture(self, package, name):
        """A file that a test reads or compares with. A genrule can make it, with a command for bash."""
        path = self.files.root / package / name
        if path.exists():
            return path
        rule, = [it for it in self.files.read(package).values() if it["kind"] == "genrule" and name in it["outs"]]
        folder = Path(self.made.name, package)
        if not (folder / name).exists():
            folder.mkdir(parents=True, exist_ok=True)
            command = re.sub(r"\$\(location (.+?)\)", lambda it: str(folder / it[1]), rule["cmd"])
            subprocess.run(["/bin/bash", "-c", command], check=True)
        return folder / name

    def script(self, test, program):
        """The shell script that upstream's own rule makes for this program, with the program's stderr kept apart."""
        rule, written = test["rule"], []
        attributes = {"arguments": [], "ulimits": [], "variables": {}, "signal": None, "status": 0} | rule

        def file(name):
            return name and SimpleNamespace(short_path=str(self.fixture(test["package"], name)))

        made = SimpleNamespace(
            actions=SimpleNamespace(declare_file=str, write=lambda _, text, **__: written.append(text)),
            attr=SimpleNamespace(**attributes),
            executable=SimpleNamespace(program=SimpleNamespace(short_path=str(program))),
            file=SimpleNamespace(input=file(rule.get("input")), output=file(rule.get("output"))),
            files=SimpleNamespace(input=[], output=[]), label=SimpleNamespace(name=test["name"]),
            runfiles=lambda _: None)
        self.files.module("//tests:defs.bzl")["_run_test_impl"](made)
        text, = written
        if text.count(OUTPUT) < 1:
            raise ValueError("upstream's script has changed")
        return text.replace(OUTPUT, f'{OUTPUT} 2> "$PROGRAM_STDERR"', 1)


OUTPUT = "> $TEST_TMPDIR/output"


def identity(package, name):
    return f"{package.removeprefix('tests/')}:{name}"


def crate_name(name):
    return name.partition(".")[0]


def resolve(package, label):
    path, _, name = label.partition(":")
    path = path.removeprefix("//") or package
    return path, name or path.rpartition("/")[2]


def excluded(rule):
    if rule["kind"] == "rattle_join":
        return JOINED
    if rule.get("processor"):
        return X86
    if rule.get("cc_deps") is not None or rule.get("rust_deps") is not None:
        return HOSTED
    if rule.get("root") in ("large_code.rt", "large_data.rt"):
        return HUGE
    return None


def modes(rule):
    """Upstream builds a few programs at O3 only."""
    return ("o3",) if rule.get("o3") else tuple(MODES)


# Building


class Builder:
    def __init__(self, compiler, out, suite):
        self.compiler, self.out, self.suite = compiler, out, suite
        self.parts, self.locks, self.lock = out / "crates", collections.defaultdict(threading.Lock), threading.Lock()

    def step(self, kind, crate, output, *words):
        """What the step said. The paths are upstream's, since a panic names its file."""
        done = subprocess.run([self.compiler, kind, *crate.words, "--threads", "1", "--output", output, *words],
                              cwd=RATTLE, stdin=subprocess.DEVNULL, capture_output=True, timeout=3600)
        said = done.stderr.decode(errors="replace")
        if done.returncode or not output.is_file():
            raise levels.Failed(kind, said.strip() or f"the compiler ended with {corpus.ending(done.returncode)}")
        return said

    def part(self, crate, extension):
        package, name = crate.key
        return self.parts / f"{package.replace('/', '.')}+{name}.{extension}"

    def front(self, crate, output=None):
        """The files that don't depend on the mode. `output` names those of a program."""
        def part(extension):
            return output / f"program.{extension}" if output else self.part(crate, extension)

        taken = self.interfaces(crate)
        if output is None:
            self.step("interface", crate, part("interface"), *taken, "--codegen-output", part("rtc"), crate.root)
        self.step("bodies", crate, part("bodies"), *taken, "--export-output", part("rtg"), crate.root)

    def interfaces(self, crate):
        return [word for it in map(lambda key: self.suite.crate(*key), crate.deps)
                for word in ("--interface", self.part(it, "interface"), "--codegen-interface", self.part(it, "rtc"))]

    def object(self, crate, mode, output, bodies):
        """Returns the notes, and why strict O3 refused if it did."""
        if mode == "baseline":
            return self.step("object", crate, output, "--baseline", *self.interfaces(crate), crate.root), None
        given = ["--notes", *MODES[mode], bodies,
                 *(self.part(it, levels.BODIES[mode]) for it in self.suite.below(crate))]
        if mode == "o3":
            try:
                return self.step("object", crate, output, "--no-fallback", *given), None
            except levels.Failed as error:
                return self.step("object", crate, output, *given), error.args[1]
        return self.step("object", crate, output, *given), None

    def prepare(self, crate, mode):
        """Builds a crate that others use, once, after those below it."""
        for it in crate.deps:
            self.prepare(self.suite.crate(*it), mode)
        with self.lock:
            lock = self.locks[crate.key]
        with lock:
            if not self.part(crate, "front.json").exists():
                self.front(crate)
                levels.save(self.part(crate, "front.json"), {})
            about = self.part(crate, f"{mode}.json")
            if not about.exists():
                said, refusal = self.object(crate, mode, self.part(crate, mode), self.part(crate, "bodies"))
                levels.save(about, {"crate": ":".join(crate.key), "second_try": refusal, "notes": levels.notes(said)})
                print("crate", mode, ":".join(crate.key), flush=True)

    def program(self, test, mode, work):
        """Builds a test's program, and returns it with what is worth knowing of the build."""
        crate = self.suite.crate(test["package"], test["name"])
        below = self.suite.below(crate)
        for it in crate.deps:
            self.prepare(self.suite.crate(*it), mode)
        elf, image, linked = work / "program.elf", work / "program.s", work / "program"
        if mode != "baseline":
            self.front(crate, work)
        said, refusal = self.object(crate, mode, work / "program.object", work / "program.bodies")
        self.step("link", crate, elf, "--unproved", work / "program.object", *(self.part(it, mode) for it in below),
                  *crate.sizes)
        if elf.stat().st_size > LARGEST:
            raise levels.Failed("translate", f"not tried: the image has {elf.stat().st_size} bytes")
        levels.command("translate", [self.out / "translator", elf, image])
        cross.check_image(image)
        levels.command("link for the Mac", ["/bin/sh", cross.LINK, image, linked])
        noted = levels.left_in(levels.notes(said)).union(*(
            levels.left_in(corpus.load(self.part(it, f"{mode}.json"))["notes"]) for it in below))
        found = levels.functions(elf, crate.words[1], mode, noted)
        row = {"mach_o": corpus.digest(linked.read_bytes()), "second_try": refusal, "notes": levels.notes(said),
               "functions": found["own_functions"] + found["library_functions"], "thunks": found["thunks"]}
        if mode != "baseline":
            own = {crate_name(it.key[1]) for it in (*below, crate) if not it.key[0].startswith("library/")}
            left = found["left"] + found["other_framed"]
            row |= {"wrappers": found["wrappers"], "unnoted": sorted(found["other_framed"]),
                    "own_from_baseline": sorted(it for it in left if it.partition("::")[0] in own),
                    "library_from_baseline": sorted(it for it in left if it.partition("::")[0] not in own)}
        return linked, row


# Running


def refused(suite):
    """The `ulimit` options that this system doesn't take, asked in the shell and the way that the tests do."""
    options = {it for test in suite.tests.values() for it in test["rule"].get("ulimits") or ()}
    return sorted(it for it in options if subprocess.run(["/bin/sh", "-c", f"ulimit {it}"], capture_output=True).returncode)


def execute(script):
    """Runs upstream's script once, in new empty folders."""
    with tempfile.TemporaryDirectory(prefix="rattle-suite-") as top:
        folder, scratch, stderr, text = Path(top, "cwd"), Path(top, "scratch"), Path(top, "stderr"), Path(top, "test.sh")
        folder.mkdir()
        scratch.mkdir()
        text.write_text(script)
        environment = corpus.ENVIRONMENT | {"TEST_TMPDIR": str(scratch), "PROGRAM_STDERR": str(stderr)}
        process = subprocess.Popen(["/bin/sh", text], cwd=folder, env=environment, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            said = process.communicate(timeout=TIMEOUT)[0].decode(errors="replace")
            status = re.search(r"^exited with (\d+)$", said, re.MULTILINE)
            status = int(status[1]) if status else "not started"
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            status = "timeout"
        output = scratch / "output"
        stdout = output.read_bytes() if output.is_file() else b""
        errors = stderr.read_bytes() if stderr.is_file() else b""
        return {"status": status, "passed": status != "timeout" and process.returncode == 0,
                "stdout": shown(stdout, top), "stderr": shown(errors, top)}


def shown(data, top):
    """An output: its size, digest and text, without the name of the folder, which every run has anew."""
    data = data.replace(os.path.realpath(top).encode(), b"$TOP").replace(top.encode(), b"$TOP")
    return {"bytes": len(data), "sha256": corpus.digest(data), "text": data[:4000].decode(errors="backslashreplace")}


def same_place(out, name, about):
    """Refuses to go on with a folder that another compiler, other sources or another Mac began."""
    path = out / name
    if path.exists() and corpus.load(path) != json.loads(json.dumps(about)):
        raise SystemExit(f"{path} is from other inputs or another host")
    levels.save(path, about)


def version(*words):
    return subprocess.run(words, check=True, capture_output=True, text=True).stdout.splitlines()[0].strip()


def run(args):
    suite, out = Suite(), args.out.resolve()
    if " " in str(out):
        raise SystemExit("upstream's script doesn't quote the program, so OUT can't have a space")
    for test in suite.tests.values():
        for it in ("input", "output"):
            if test["rule"].get(it):
                suite.fixture(test["package"], test["rule"][it])
    out.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        tempfile.tempdir = levels.SHORT
    compiler = args.compiler.resolve(strict=True)
    if not (out / "translator").exists():
        mir_replay.translator(out)
    without = refused(suite)
    commit = version("git", "-C", str(ROOT), "rev-parse", "HEAD:rattle")
    if commit != levels.tree():
        raise SystemExit("the sources changed")
    same_place(out, "about.json", {
        "compiler": corpus.digest(compiler.read_bytes()), "sources": commit, "host": levels.host(),
        "clang": version("xcrun", "clang", "--version"), "sdk": version("xcrun", "--show-sdk-version"),
        "rustc": version("rustc", "--version"),
        "refused_limits": without, "runs": args.runs})
    builder, running = Builder(compiler, out, suite), threading.Lock()
    (out / "crates").mkdir(exist_ok=True)
    left = []
    for name, test in suite.tests.items():
        if test["excluded"] or args.only and not re.search(args.only, name):
            continue
        for mode in args.modes:
            path = out / "tests" / mode / f"{name.replace('/', '.')}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            if mode in test["modes"] and not path.exists():
                left.append((name, test, mode, path))
    print(f"{len(left)} left", flush=True)

    def one(item):
        name, test, mode, path = item
        levels.enough_disk(out, args.disk)
        if set(test["rule"].get("ulimits") or ()) & set(without):
            row = {"outcome": "excluded", "reason": LIMIT}
        else:
            work = out / "work" / f"{mode}-{path.stem}"
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            try:
                program, row = builder.program(test, mode, work)
            except (levels.Failed, subprocess.TimeoutExpired, ValueError) as error:
                step, reason = error.args if isinstance(error, levels.Failed) else (type(error).__name__, str(error))
                row = {"outcome": "not built", "step": step, "reason": reason.replace(str(out), "$OUT")[:2000]}
            else:
                # One at a time: some tests need a port of their own, and others count what else goes on.
                script, runs = suite.script(test, program), []
                with running:
                    for _ in range(args.runs):
                        runs.append(execute(script))
                passed = sum(it["passed"] for it in runs)
                distinct = [it for n, it in enumerate(runs) if it not in runs[:n]]
                row |= {"outcome": "pass" if passed == len(runs) else "fail", "passed": passed, "results": distinct}
                if row["outcome"] == "fail":
                    kept = out / "failed" / f"{mode}-{path.stem}"
                    kept.parent.mkdir(exist_ok=True)
                    program.replace(kept)
            shutil.rmtree(work)
        levels.save(path, {"test": name, "mode": mode} | row)
        return row

    counts = collections.Counter()
    with levels.no_crash_reports(), concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        waiting = {pool.submit(one, it): it for it in left}
        try:
            for number, it in enumerate(concurrent.futures.as_completed(waiting), 1):
                name, _, mode, _ = waiting[it]
                row = it.result()
                counts[row["outcome"]] += 1
                said = "" if row["outcome"] == "pass" else ": " + (
                    f"{row['reason'].splitlines()[0]}" if "reason" in row
                    else f"{row['passed']} of {args.runs}, status {row['results'][0]['status']}")
                print(f"{number}/{len(left)} {mode} {name} {row['outcome']}{said}", flush=True)
        finally:
            for it in waiting:
                it.cancel()
    print(dict(counts))


# Results


def cell(value):
    return "-" if value in (None, "") else str(value)


def flat(row, runs):
    """One line of a mode's table. `details.json` has the rest for a test that didn't pass."""
    line = {"test": row["test"], "outcome": row["outcome"]}
    if row["outcome"] == "excluded":
        line["excluded_because"] = row["reason"]
    if "mach_o" in row:
        line |= {"mach_o": row["mach_o"], "functions": row["functions"], "second_try": "yes" if row["second_try"] else ""}
        line |= {it: len(row[it]) for it in ("own_from_baseline", "library_from_baseline") if it in row}
    if "results" in row:
        shows = next((it for it in row["results"] if not it["passed"]), row["results"][0])
        stderr = shows["stderr"]
        line |= {"status": shows["status"], "passed": f"{row['passed']}/{runs}", "stdout_bytes": shows["stdout"]["bytes"],
                 "stdout_sha256": shows["stdout"]["sha256"] if shows["stdout"]["bytes"] else "",
                 "stderr_bytes": stderr["bytes"], "stderr": json.dumps(stderr["text"][:300]) if stderr["bytes"] else ""}
    return [cell(line.get(it)) for it in FIELDS]


def collect(args):
    suite, out = Suite(), args.out.resolve(strict=True)
    about, details = corpus.load(out / "about.json"), {}
    args.results.mkdir(parents=True, exist_ok=True)
    fallbacks = {}
    for mode in MODES:
        rows, names, unnoted, second = [], collections.defaultdict(list), set(), []
        for name, test in suite.tests.items():
            if test["excluded"]:
                rows.append({"test": name, "outcome": "excluded", "reason": test["excluded"]})
            elif mode in test["modes"]:
                rows.append(corpus.load(out / "tests" / mode / f"{name.replace('/', '.')}.json"))
        with open(args.results / f"{mode}.tsv", "w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, quotechar=None)
            writer.writerow(FIELDS)
            writer.writerows(flat(it, about["runs"]) for it in rows)
        for row in rows:
            if row["outcome"] in ("fail", "not built"):
                keep = ("step", "reason", "passed", "results")
                details.setdefault(row["test"], {})[mode] = {it: row[it] for it in keep if it in row}
            for name in row.get("own_from_baseline", ()):
                names[name].append(row["test"])
            for name in row.get("library_from_baseline", ()):
                names[name].append(None)
            unnoted.update(row.get("unnoted", ()))
            if row.get("second_try"):
                second.append({"test": row["test"], "reason": row["second_try"]})
        crates = [corpus.load(it) for it in sorted((out / "crates").glob(f"*.{mode}.json"))]
        second += [{"crate": it["crate"], "reason": it["second_try"]} for it in crates if it["second_try"]]
        if mode != "baseline":
            reasons = collections.Counter(why for row in (*rows, *crates) for _, loss, why in row.get("notes", ())
                                          if loss == levels.LEFT)
            fallbacks[mode] = {
                "whole_crates_built_at_a_second_try": second,
                "reasons_in_the_notes": dict(reasons.most_common()),
                "test_functions": {it: tests for it, tests in sorted(names.items()) if None not in tests},
                "library_functions": {it: len(tests) for it, tests in sorted(names.items()) if None in tests},
                "without_a_note": sorted(unnoted)}
    corpus.write_json(args.results / "details.json", about | {"tests": details})
    (args.results / "fallbacks.json").write_text(json.dumps(fallbacks, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.results}")


def table(path):
    with open(path, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def explained(path=REASONS):
    """What reasons.tsv says of each test and mode."""
    found = {}
    for row in table(path):
        for mode in row["modes"].split(","):
            if (row["test"], mode) in found:
                raise ValueError(f"two reasons for {row['test']} in {mode}")
            found[row["test"], mode] = row
    return found


def git(*words):
    return subprocess.run(["git", "-C", ROOT, *words], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def available(tree):
    """Whether this clone has a `rattle` folder of its history. A shallow one can lack it."""
    return git("cat-file", "-e", tree).returncode == 0


@functools.lru_cache
def declared_in(tree):
    """The suite as an earlier `rattle` folder of this repository declares it, since upstream adds and changes tests."""
    if not available(tree):
        raise SystemExit(f"the results are of the sources {tree}, which this clone lacks. git fetch --unshallow gets them")
    folder = tempfile.TemporaryDirectory(prefix="rattle-suite-sources-")
    atexit.register(folder.cleanup)
    done = git("archive", tree, "tests", ":(glob)**/*.bzl")
    done.check_returncode()
    subprocess.run(["tar", "-xf", "-", "-C", folder.name], input=done.stdout, check=True)
    return Suite(folder.name)


def check(args):
    about, wrong = corpus.load(args.results / "details.json"), []
    suite = declared_in(about["sources"])
    reasons, used, summary = explained(args.reasons), set(), {}
    for mode in MODES:
        rows = {it["test"]: it for it in table(args.results / f"{mode}.tsv")}
        wanted = [it for it, test in suite.tests.items() if test["excluded"] or mode in test["modes"]]
        if list(rows) != wanted:
            wrong.append(f"{mode}: the tests aren't those of the BUILD files")
        counts = collections.Counter(it["outcome"] for it in rows.values())
        kinds = collections.Counter()
        for name, row in rows.items():
            test, outcome = suite.tests.get(name), row["outcome"]
            if test and left_out(test, about) != row["excluded_because"]:
                wrong.append(f"{mode} {name}: it is left out for another reason, or not at all")
            if outcome == "pass" and test and wrongly_passed(suite, test, row):
                wrong.append(f"{mode} {name}: it passed with another status or output than declared")
            if outcome in ("fail", "not built"):
                reason = reasons.get((name, mode))
                if reason is None:
                    wrong.append(f"{mode} {name}: {outcome} without a reason")
                else:
                    used.add((name, mode))
                    kinds[reason["kind"]] += 1
        summary[mode] = {"tests": len(rows)} | dict(sorted(counts.items())) | {
            "failures": dict(sorted(kinds.items())),
            "exclusions": dict(collections.Counter(it["excluded_because"] for it in rows.values()
                                                   if it["outcome"] == "excluded").most_common())}
        for it in ("functions", "own_from_baseline", "library_from_baseline"):
            numbers = [int(row[it]) for row in rows.values() if row[it] != "-"]
            if numbers:
                summary[mode][it] = {"sum": sum(numbers), "programs": sum(n > 0 for n in numbers)}
    wrong += [f"{mode} {name}: a reason, but it didn't fail" for name, mode in sorted(set(reasons) - used)]
    for mode, it in summary.items():
        print(f"{mode}: {json.dumps(it, indent=1)}")
    print("\n".join(wrong) or "every result fits its declaration, and every failure has a reason")
    return bool(wrong)


def left_out(test, about):
    """Why a test is left out, as its line says it."""
    refuses = set(test["rule"].get("ulimits") or ()) & set(about["refused_limits"])
    return test["excluded"] or (LIMIT if refuses else "-")


def wrongly_passed(suite, test, row):
    rule = test["rule"]
    output = rule.get("output")
    expect = suite.fixture(test["package"], output).read_bytes() if output else b""
    digest = corpus.digest(expect) if expect else "-"
    done = row["passed"].partition("/")
    return (int(row["status"]), row["stdout_sha256"], done[0]) != (rule["status"], digest, done[2])


def peer(args):
    """Test by test, against the verdicts that punnerud/rattle-mpe publishes for its own compiler."""
    names = {"baseline": "baseline", "quick": "dev"}
    theirs = {(it["label"].removeprefix("tests/"), it["variant"]): it for it in table(args.targets)}
    for mode, variant in names.items():
        ours = {it["test"]: it["outcome"] for it in table(args.results / f"{mode}.tsv")}
        shared = [it for it in ours if (it, variant) in theirs]
        pairs = collections.defaultdict(list)
        for name in shared:
            pairs[ours[name], theirs[name, variant]["status"]].append(name)
        print(f"{mode}: {len(shared)} tests in both, {len(ours) - len(shared)} only here")
        for (one, other), tests in sorted(pairs.items()):
            listed = "" if (one, other) == ("pass", "pass") else ": " + ", ".join(tests)
            print(f"  here {one}, there {other}: {len(tests)}{listed}")


def show(_):
    suite = Suite()
    counts = collections.Counter(it["excluded"] or "to run" for it in suite.tests.values())
    for name, test in suite.tests.items():
        print(name, test["excluded"] or ",".join(test["modes"]), sep="\t")
    print(f"{len(suite.tests)} tests:", dict(counts), "Other kinds:", dict(suite.others), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)

    def add(name, function):
        made = commands.add_parser(name)
        made.set_defaults(function=function)
        return made

    add("list", show)
    made = add("run", run)
    made.add_argument("compiler", type=Path)
    made.add_argument("out", type=Path)
    made.add_argument("--modes", type=lambda text: text.split(","), default=list(MODES),
                      help="of baseline, quick and o3 (default: all)")
    made.add_argument("--jobs", type=int, default=2, help="how many programs to build at once (default: 2)")
    made.add_argument("--runs", type=int, default=3, help="runs of each program (default: 3)")
    made.add_argument("--only", help="a regular expression that the tests' names have to match")
    made.add_argument("--disk", type=float, default=25, help="stop below this many free GB (default: 25)")
    made = add("collect", collect)
    made.add_argument("out", type=Path)
    made.add_argument("results", type=Path, nargs="?", default=RESULTS)
    made = add("check", check)
    made.add_argument("results", type=Path, nargs="?", default=RESULTS)
    made.add_argument("--reasons", type=Path, default=REASONS)
    made = add("peer", peer)
    made.add_argument("targets", type=Path)
    made.add_argument("results", type=Path, nargs="?", default=RESULTS)
    args = parser.parse_args()
    if not set(getattr(args, "modes", ())) <= set(MODES):
        parser.error(f"the modes are {', '.join(MODES)}")
    return args.function(args)


if __name__ == "__main__":
    sys.exit(main())
