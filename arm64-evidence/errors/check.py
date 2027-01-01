#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run every `errors_test` of the BUILD.bazel files with one compiler, without Bazel.

    check.py list                                 the tests, and whether each expected report fits its source
    check.py run COMPILER OUT [--jobs N]          every test, on an ARM64 Mac or ARM64 Linux
    check.py same OUT1/results.json OUT2/results.json

A test passes only if the compiler exits with 1, prints exactly the expected report, prints nothing
else and leaves no file. A signal, a timeout, another status, an accepted source, another message, another
place and an output file are each told apart. OUT is a new folder. It gets results.json and every report.
"""

import argparse
import ast
import builtins
import concurrent.futures
import dataclasses
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2] / "rattle"
FOLDERS = ("compiler", "examples", "library", "tests", "tools")
MACHINE = "@platforms//cpu:aarch64"
SECONDS = 300
ADDED = "// One more line.\n"


# The tests and crates of the BUILD.bazel files.

@dataclasses.dataclass(frozen=True)
class Test:
    label: str
    package: str
    source: str
    expected: str
    deps: tuple
    const_eval: bool


@dataclasses.dataclass(frozen=True)
class Crate:
    package: str
    name: str
    root: str
    deps: tuple

    @property
    def is_library(self):
        return self.package == f"library/{self.name}"


def glob_in(folder):
    """Bazel's `glob`. A folder below with a BUILD.bazel of its own is another package."""
    def glob(patterns, exclude=(), **_):
        def matches(path, each):
            return any(re.fullmatch(re.escape(it).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*"), path) for it in each)

        found = []
        for path in sorted(it.relative_to(folder) for it in folder.rglob("*") if it.is_file()):
            is_ours = not any((folder / it / "BUILD.bazel").exists() for it in path.parents if it != Path("."))
            if is_ours and matches(path.as_posix(), patterns) and not matches(path.as_posix(), exclude):
                found.append(path.as_posix())
        return found
    return glob


def calls(package, rule):
    """The attributes of each call of a rule in a package. A BUILD.bazel file is also a Python program."""
    folder, found = ROOT / package, []
    text = (folder / "BUILD.bazel").read_text(encoding="utf-8")
    names = {"glob": glob_in(folder), "select": lambda it: it.get(MACHINE, it.get("//conditions:default"))}

    def load(_, *loaded, **renamed):
        for name in (*loaded, *renamed):
            names[name] = lambda **attributes: None
        if rule in loaded:
            names[rule] = lambda **attributes: found.append(attributes)

    names["load"] = load
    for name in {it.func.id for it in ast.walk(ast.parse(text)) if isinstance(it, ast.Call) and isinstance(it.func, ast.Name)}:
        if not hasattr(builtins, name):
            names.setdefault(name, lambda *_, **attributes: None)
    exec(compile(text, str(folder / "BUILD.bazel"), "exec"), names)
    return found


def full(label, package):
    """A label as (package, name)."""
    if label.startswith(":"):
        return package, label[1:]
    folder, _, name = label.removeprefix("//").partition(":")
    return folder, name or folder.rpartition("/")[2]


def tests():
    found = []
    for top in FOLDERS:
        for file in sorted((ROOT / top).rglob("BUILD.bazel")):
            if not re.search(r"\berrors_test\(", file.read_text(encoding="utf-8")):
                continue
            package = file.parent.relative_to(ROOT).as_posix()
            for it in calls(package, "errors_test"):
                unknown = set(it) - {"name", "size", "src", "expected", "deps", "const_eval"}
                if unknown:
                    raise ValueError(f"//{package}:{it['name']}: no reading for {sorted(unknown)}")
                deps = tuple(full(label, package) for label in it.get("deps", []))
                found.append(Test(f"//{package}:{it['name']}", package, it["src"], it["expected"], deps, it.get("const_eval", True)))
    if len({it.label for it in found}) != len(found):
        raise ValueError("two tests have one label")
    return found


def crates(wanted):
    """Each crate that the tests need, after those below it."""
    found = {}

    def visit(label):
        if label in found:
            return
        package, name = label
        attributes = next(it for it in calls(package, "rattle_library") if it["name"] == name)
        known = {"name", "deps", "uses_core", "const_eval", "large", "needs_type_depth", "proved", "sliced", "unproved"}
        if set(attributes) - known:
            raise ValueError(f"//{package}:{name}: no reading for {sorted(set(attributes) - known)}")
        roots = [it for it in ("src/lib.rs", "src/lib.rt") if (ROOT / package / it).is_file()]
        if len(roots) != 1:
            raise ValueError(f"//{package}:{name}: the root module is one of {roots}")
        core = ["//library/core"] if attributes.get("uses_core", True) else []
        deps = tuple(full(it, package) for it in core + attributes.get("deps", []))
        for it in deps:
            visit(it)
        found[label] = Crate(package, name, roots[0], deps)

    for test in wanted:
        for label in test.deps:
            visit(label)
    return found


# The compiler's reports.

@dataclasses.dataclass(frozen=True)
class Place:
    role: str  # "error", or what a note says of it
    path: str
    line: int
    column: int
    text: str
    width: int


@dataclasses.dataclass(frozen=True)
class Diagnostic:
    message: str
    places: tuple
    advice: tuple = ()

    @property
    def kind(self):
        """The message without the names in it, as Rattle's errors have no codes."""
        return re.sub(r"`[^`]*`", "`…`", self.message)


PLACE = re.compile(r"(?: *--> |note: (?P<role>[a-z ]+) at )(?P<path>[^\n]+?):(?P<line>\d+):(?P<column>\d+)\n"
                   r"(?P<margin> +) \|\n(?P<number>\d+) \| (?P<text>[^\n]*)\n(?P=margin) \| (?P<indent> *)(?P<carets>\^+)\n")
ADVICE = re.compile(r"note: (you may mean [^\n]+)\n")
HEAD = re.compile(r"error: ([^\n]+)\n")
COUNT = re.compile(r"found (\d+) errors?\n")


def parse(report):
    """The diagnostics of a whole report. Text that is no part of one is a ValueError."""
    found, at = [], 0
    while (head := HEAD.match(report, at)):
        at, places, advice = head.end(), [], []
        while True:
            if (it := PLACE.match(report, at)):
                line, column = int(it["line"]), int(it["column"])
                if int(it["number"]) != line or len(it["margin"]) != len(it["number"]) or len(it["indent"]) != column - 1:
                    raise ValueError(f"line {line} is shown wrongly")
                places.append(Place(it["role"] or "error", it["path"], line, column, it["text"], len(it["carets"])))
            elif (it := ADVICE.match(report, at)):
                advice.append(it[1])
            else:
                break
            at = it.end()
        found.append(Diagnostic(head[1], tuple(places), tuple(advice)))
        if not places:
            break  # an error of the whole run, which has no count
        if report[at:at + 1] != "\n":
            raise ValueError("a diagnostic has no end")
        at += 1
    if found and found[-1].places:
        count = COUNT.match(report, at)
        if not count or int(count[1]) != len(found):
            raise ValueError("the count of errors is wrong or missing")
        at = count.end()
    if not found or at != len(report):
        raise ValueError(f"no reading for {report[at:at + 80]!r}")
    return found


def printable(line):
    return "".join(" " if ord(it) < 0x20 or ord(it) == 0x7f else "\u00a0" if 0x80 <= ord(it) < 0xa0 else it for it in line)


def misplaced(report, folder):
    """The places of a report that don't show the line of the source that they name."""
    wrong = []
    for it in (place for diagnostic in report for place in diagnostic.places):
        lines = (folder / it.path).read_text(encoding="utf-8").split("\n")
        shown = printable(lines[it.line - 1].removesuffix("\r")) if it.line <= len(lines) else None
        if shown != it.text or it.column + it.width - 1 > max(len(it.text), it.column):
            wrong.append(f"{it.path}:{it.line}:{it.column}")
    return wrong


def moved(report, path):
    """The same report after ADDED was put before the first line of `path`. What names the whole file stays on its first line."""
    def move(it):
        if it.path != path:
            return it
        if (it.line, it.column) == (1, 1):
            return dataclasses.replace(it, text=ADDED[:-1])
        return dataclasses.replace(it, line=it.line + 1)
    return [dataclasses.replace(it, places=tuple(map(move, it.places))) for it in report]


# The verdict on one run.

def judge(status, output, errors, files, expected):
    """What is wrong with one run, as a list of (kind, detail). `status` is None after a timeout, and
    `expected` is the whole report as text, or a list of diagnostics."""
    wrong = []
    if status is None:
        wrong.append(("timeout", f"{SECONDS} s"))
    elif status < 0:
        wrong.append(("crash", signal.Signals(-status).name))
    elif status == 0:
        wrong.append(("accepted", "status 0"))
    elif status != 1:
        wrong.append(("status", str(status)))
    if files:
        wrong.append(("wrote", ", ".join(files)))
    if output:
        wrong.append(("stdout", repr(output[:80])))

    wanted = parse(expected) if isinstance(expected, str) else expected
    try:
        text = errors.decode()
        found = parse(text)
    except ValueError as error:
        return wrong + [("report", str(error))]
    if [it.message for it in found] != [it.message for it in wanted]:
        wrong.append(("class", first_difference([it.message for it in wanted], [it.message for it in found])))
    elif [it.places for it in found] != [it.places for it in wanted]:
        wrong.append(("location", first_difference([it.places for it in wanted], [it.places for it in found])))
    elif found != wanted or isinstance(expected, str) and text != expected:
        wrong.append(("text", "the diagnostics are equal, and the text isn't"))
    return wrong


def first_difference(wanted, found):
    for left, right in zip(wanted, found):
        if left != right:
            return f"expected {left}, found {right}"
    return f"expected {len(wanted)}, found {len(found)}"


def run(words, folder, output):
    """Runs a compiler that should write nothing: its status, both outputs and the files that it left."""
    output.parent.mkdir(parents=True)
    # stdout and stderr are files outside the folder that has to stay empty.
    logs = [output.parent.with_name(output.parent.name + it) for it in (".stdout", ".stderr")]
    with logs[0].open("wb") as out, logs[1].open("wb") as err:
        try:
            status = subprocess.run(words, cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=SECONDS).returncode
        except subprocess.TimeoutExpired:
            status = None
    files = sorted(it.name for it in output.parent.iterdir())
    written, errors = (it.read_bytes() for it in logs)
    logs[0].unlink()
    return status, written, errors, files


# All tests with one compiler.

def digest(data):
    return hashlib.sha256(data).hexdigest()


def tree(folder):
    """One digest of every file below a folder, with its name, and how many there are."""
    lines = [f"{it.relative_to(folder).as_posix()} {digest(it.read_bytes())}\n" for it in sorted(folder.rglob("*")) if it.is_file()]
    return digest("".join(lines).encode()), len(lines)


def interfaces(built, labels, layouts):
    words = []
    for label in labels:
        words += ["--interface", built[label] + ".rti"]
    for label in labels if layouts else ():
        words += ["--codegen-interface", built[label] + ".rtc"]
    return words


def build_crates(compiler, found, source, folder):
    """Does as `_compile` in rattle/bazel/rules.bzl, for the two files that a dependent reads."""
    built = {}
    for number, (label, crate) in enumerate(found.items()):
        name = str(folder / f"{number}-{crate.name}")
        words = [compiler, "interface", "--crate-name", crate.name, *(["--library-crates", crate.name] if crate.is_library else []),
                 "--output", name + ".rti", "--codegen-output", name + ".rtc", *interfaces(built, crate.deps, True),
                 f"{crate.package}/{crate.root}"]
        subprocess.run(words, cwd=source, stdin=subprocess.DEVNULL, check=True, timeout=SECONDS)
        built[label] = name
    return built


def command(compiler, test, built, output):
    """Does as `_errors_test_impl` in rattle/tests/defs.bzl, but for the output, which there is /dev/null."""
    step = ["object", "--baseline"] if test.const_eval else ["interface"]
    return [compiler, *step, "--crate-name", "app", "--output", output, *([] if test.deps else ["--library-crates", "app"]),
            *interfaces(built, test.deps, test.const_eval), Path(test.source).name]


def check(compiler, test, built, source, out):
    """Runs a test as it is, and again with one more line before the source."""
    folder, name = (source / test.package / test.source).parent, Path(test.source).name
    expected = (source / test.package / test.expected).read_text(encoding="utf-8")
    stem = test.label.removeprefix("//").replace("/", ".").replace(":", ".")

    seen = run(command(compiler, test, built, out / "reports" / stem / "app.object"), folder, out / "reports" / stem / "app.object")
    faults = judge(*seen, expected)

    other = out / "moved" / stem
    shutil.copytree(folder, other)
    (other / name).write_bytes(ADDED.encode() + (folder / name).read_bytes())
    left = out / "moved-reports" / stem / "app.object"
    wanted = moved(parse(expected), name)
    faults += [(f"moved {kind}", detail) for kind, detail in judge(*run(command(compiler, test, built, left), other, left), wanted)]
    shutil.rmtree(other)
    return {"test": test.label, "status": seen[0], "report": digest(seen[2]), "errors": len(parse(expected)), "faults": faults}


def control(compiler, test, built, folder):
    """A source with no error, compiled as a test is. The verdict has to be that it was accepted and that a file is there."""
    folder.mkdir()
    (folder / "good.rt").write_text("pub fn same(it: u8) -> u8 { it }\n")
    good, output = dataclasses.replace(test, source="good.rt"), folder / "good" / "app.object"
    seen = run(command(compiler, good, built, output), folder, output)
    return [kind for kind, _ in judge(*seen, [])]


def host():
    system = {"Darwin": f"macOS {platform.mac_ver()[0]}", "Linux": f"Linux {platform.release()}"}[platform.system()]
    return f"{system}, {platform.machine()}"


def run_all(compiler, out, jobs):
    out.mkdir(parents=True)
    out, compiler = out.resolve(), compiler.resolve(strict=True)
    wanted = tests()
    below = crates(wanted)
    # The compiler never sees the checkout, only this copy.
    source = out / "source"
    for package in sorted({it.package for it in (*wanted, *below.values())}):
        if not (source / package).exists():
            shutil.copytree(ROOT / package, source / package, symlinks=False)
    before = tree(source)
    (out / "crates").mkdir()
    built = build_crates(compiler, below, source, out / "crates")

    results = []
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for it in pool.map(lambda test: check(compiler, test, built, source, out), wanted):
            results.append(it)
            for kind, detail in it["faults"]:
                print(f"FAIL {it['test']}: {kind}: {detail}", flush=True)
    accepted = control(compiler, next(it for it in wanted if it.deps and it.const_eval), built, out / "control")
    is_same = tree(source) == before
    failed = sum(bool(it["faults"]) for it in results)
    ok = not failed and is_same and accepted[:2] == ["accepted", "wrote"]
    lines = "".join(f"{it['test']} {it['status']} {it['report']}\n" for it in results)
    record = {"host": host(), "compiler": digest(compiler.read_bytes()), "sources": before[0], "passed": ok, "tests": len(results),
              "failed": failed, "errors": sum(it["errors"] for it in results), "reports": digest(lines.encode()),
              "sources_unchanged": is_same, "good_source": accepted, "results": results}
    (out / "results.json").write_text(json.dumps(record, indent=1) + "\n")
    print(f"{'PASS' if ok else 'FAIL'} {len(results) - failed} of {len(results)} tests on {record['host']}, twice each; "
          f"{record['errors']} errors; reports {record['reports'][:16]}; "
          f"a good source: {', '.join(accepted)}; sources {'un' if is_same else ''}changed")
    return ok


def list_tests():
    wanted, wrong = tests(), []
    used = {f"{it.package}/{it.expected}" for it in wanted}
    others = sorted({it.relative_to(ROOT).as_posix() for top in FOLDERS for it in (ROOT / top).rglob("*.stderr")} - used)
    reports = {}
    for it in wanted:
        folder = (ROOT / it.package / it.source).parent
        reports[it.label] = parse((ROOT / it.package / it.expected).read_text(encoding="utf-8"))
        wrong += [f"{it.label}: {place}" for place in misplaced(reports[it.label], folder)]
    every = [it for report in reports.values() for it in report]
    print(f"{len(wanted)} tests in {len({it.package for it in wanted})} packages, with {len(crates(wanted))} crates below them")
    print(f"{len(every)} errors of {len({it.kind for it in every})} kinds, at {sum(len(it.places) for it in every)} places")
    print(f"{sum(not it.places for it in every)} errors have no place")
    print("\n".join(f"no errors_test reads {it}" for it in others))
    print("\n".join(f"not the source's line: {it}" for it in wrong) or "each place shows the line of the source that it names")
    return not wrong


def is_same(first, second):
    left, right = (json.loads(it.read_text()) for it in (first, second))
    pairs = {it["test"]: it["report"] for it in left["results"]}, {it["test"]: it["report"] for it in right["results"]}
    differ = sorted(it for it in pairs[0].keys() | pairs[1].keys() if pairs[0].get(it) != pairs[1].get(it))
    ok = not differ and left["passed"] and right["passed"] and left["sources"] == right["sources"]
    print("\n".join(f"differs: {it}" for it in differ))
    print(f"{'PASS' if ok else 'FAIL'} {len(pairs[0])} reports on {left['host']} and {len(pairs[1])} on {right['host']}, {len(differ)} differ")
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("list")
    step = steps.add_parser("run")
    step.add_argument("compiler", type=Path)
    step.add_argument("out", type=Path, help="a new folder")
    step.add_argument("--jobs", type=int, default=2)
    step = steps.add_parser("same")
    step.add_argument("results", type=Path, nargs=2)
    options = parser.parse_args()
    if options.step == "list":
        return list_tests()
    if options.step == "same":
        return is_same(*options.results)
    return run_all(options.compiler, options.out, options.jobs)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
