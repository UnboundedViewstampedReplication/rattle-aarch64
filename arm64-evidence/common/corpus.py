#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The common comparison set: upstream's test programs, frozen with what each does on x86-64 Linux.

  corpus.py check RATTLE                       compare a checkout's `rattle` folder with the manifest
  corpus.py build COMPILER RATTLE OUT          build every program with a Linux bootstrap compiler
  corpus.py run PROGRAMS RESULT [--runs N]     run every program as the manifest says, and record it
  corpus.py compare RESULT                     compare a record with the manifest, raw and normalized
  corpus.py freeze UPSTREAM BUILT RESULT...    write the manifest from the reference's records

PROGRAMS is a folder with an executable for each case, named by its `label`.
"""

import argparse
import base64
import collections
import concurrent.futures
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import declared

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"
LIBRARY = ("core", "os", "access", "heap", "global", "alloc", "std")
KINDS = ("interface", "codegen-interface", "object")
TIMEOUT = 180

# `bare` is how Qubitpage's run.sh starts a program. `declared` is how upstream's `program_test` does.
# Both give it an empty standard input, a new empty folder to start in, and files for its two outputs.
PROTOCOLS = ("bare", "declared")
SCRATCH = "$SCRATCH"
ENVIRONMENT = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}

# How a program that panics, or that overflows or aborts, ends on each system. Only `compare` uses it.
PANIC, OVERFLOW = "panic", "overflow or abort"
ENDINGS = {
    "signal SIGILL": PANIC,
    "signal SIGTRAP": OVERFLOW,
    # Qubitpage's runtimes for macOS and Windows turn a panic into this. No case exits with 101 on Linux.
    "exit 101": PANIC,
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def label(path):
    """Qubitpage's name for a program, from its file's path below `tests`."""
    name = path.removeprefix("tests/").removesuffix(".rt").removesuffix("/src/main")
    return "".join("_" if it in "/.-" else it for it in name)


def case_id(path):
    return path.removeprefix("tests/").removesuffix(".rt").removesuffix("/src/main")


def ending(status):
    """A wait status as Python gives it: negative for a signal."""
    return f"exit {status}" if status >= 0 else f"signal {signal.Signals(-status).name}"


def shell_status(text):
    """The number that a shell reports, which is what upstream's declarations and Qubitpage's records hold."""
    kind, value = text.split()
    return int(value) if kind == "exit" else 128 + signal.Signals[value]


def load(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def write_json(path, value, rows=()):
    """One line for each item of the lists named in `rows`, so that a change to a case is a change to a line."""
    lines = []
    for key, item in value.items():
        if key in rows:
            body = ",\n".join("  " + json.dumps(it, ensure_ascii=False) for it in item)
            lines.append(f" {json.dumps(key)}: [\n{body}\n ]")
        else:
            lines.append(f" {json.dumps(key)}: {json.dumps(item, ensure_ascii=False)}")
    Path(path).write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


# Building


def step(compiler, kind, name, output, root, deps, cwd):
    command = [compiler, kind, "--library-crates", ",".join(LIBRARY), "--crate-name", name, "--output", output]
    if kind == "object":
        command.append("--baseline")
    for dep in deps:
        command += ["--interface", f"{dep}.interface", "--codegen-interface", f"{dep}.codegen-interface"]
    return subprocess.run([*command, root], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)


def library_dependencies(rattle, name):
    text = (rattle / "library" / name / "BUILD.bazel").read_text()
    found = [it for it in LIBRARY if f'"//library/{it}"' in text and it != name]
    return found if name == "core" or "core" in found else ["core", *found]


def build_library(compiler, rattle, out):
    for name in LIBRARY:
        deps = [out / it for it in library_dependencies(rattle, name)]
        for kind in KINDS:
            done = step(compiler, kind, name, out / f"{name}.{kind}", f"library/{name}/src/lib.rt", deps, rattle)
            if done.returncode:
                raise SystemExit(f"{name} {kind}: {done.stderr.decode(errors='replace')[:2000]}")


def build_one(compiler, rattle, out, path):
    """Builds one file with nothing but `core` and `std`, from the unchanged sources."""
    name, work = label(path), out / "work" / label(path)
    work.mkdir(parents=True)
    # The file's own folder is the current one, so a panic names the file as `rattle build` in that folder does.
    root = rattle / path
    deps = [out / "library" / it for it in ("core", "std")]
    done = step(compiler, "object", name, work / "program.object", root.name, deps, root.parent)
    if done.returncode == 0:
        objects = [work / "program.object", *(out / "library" / f"{it}.object" for it in LIBRARY)]
        done = subprocess.run([compiler, "link", "--library-crates", ",".join(LIBRARY), "--crate-name", name,
                               "--output", out / "bin" / name, "--unproved", *objects],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
    shutil.rmtree(work)
    if done.returncode:
        # A compiler that itself panics may say nothing.
        reason = done.stderr.decode(errors="replace").strip() or f"the compiler ended with {ending(done.returncode)}"
        return {"path": path, "built": False, "reason": reason[:600]}
    program = out / "bin" / name
    program.chmod(0o755)
    return {"path": path, "built": True, "sha256": digest(program.read_bytes())}


def build(args):
    compiler, rattle, out = args.compiler.resolve(), args.rattle.resolve(), args.out.resolve()
    for name in ("library", "bin", "work"):
        (out / name).mkdir(parents=True)
    build_library(compiler, rattle, out / "library")
    paths = [path for path, *_ in declared.candidates(rattle)]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda path: build_one(compiler, rattle, out, path), paths))
    write_json(out / "build.json", {"compiler": digest(compiler.read_bytes()), "programs": rows}, rows=("programs",))
    write_json(out / "cases.json", {"cases": survey(rattle)[0]}, rows=("cases",))
    print(f"built {sum(it['built'] for it in rows)} of {len(rows)}")


# Running


def limits(options):
    """The `ulimit` options of a declaration, such as `-s 8192`, as resource limits in bytes."""
    names = {"-s": resource.RLIMIT_STACK, "-v": resource.RLIMIT_AS}
    return [(names[option], int(value) * 1024) for option, value in (it.split() for it in options)]


def limiter(options):
    def prepare():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        for name, value in limits(options):
            resource.setrlimit(name, (value, resource.getrlimit(name)[1]))
    return prepare


def refused(cases):
    """The `ulimit` options that this system doesn't take. Linux takes them all."""
    options = sorted({it for case in cases for name in PROTOCOLS for it in case["protocols"][name]["ulimits"]})
    found = []
    for option in options:
        try:
            subprocess.run(["/usr/bin/env", "true"], preexec_fn=limiter([option]), check=True, capture_output=True)
        except (subprocess.SubprocessError, OSError):
            found.append(option)
    return found


def lowering(options):
    """How to start a program if one of its options lowers the stack's limit on macOS, and those options.

    macOS refuses that in a child of any thread but the main one, and `run_cases` starts programs from other threads.
    So there a shell does it, and `env` then gives the program the same environment as without a shell.
    """
    soft = resource.getrlimit(resource.RLIMIT_STACK)[0]
    found = [it for it in options if it.startswith("-s ") and limits([it])[0][1] < soft]
    if platform.system() != "Darwin" or not found:
        return [], []
    return ["/bin/sh", "-c", " && ".join(f"ulimit -S {it}" for it in found) + ' && exec "$0" "$@"',
            "/usr/bin/env", "-i", *(f"{name}={value}" for name, value in ENVIRONMENT.items())], found


def execute(program, protocol, without=()):
    """Runs a program once. The two outputs are files, as in both upstream's and Qubitpage's scripts."""
    options = [it for it in protocol["ulimits"] if it not in without]
    first, found = lowering(options)
    prepare = limiter([it for it in options if it not in found])
    with tempfile.TemporaryDirectory(prefix="rattle-common-") as top:
        folder, scratch = Path(top, "cwd"), Path(top, "scratch")
        folder.mkdir()
        scratch.mkdir()
        # Upstream's test writes the output into the folder that it passes, so a program may see that file there.
        paths = scratch / "output", Path(top, "stderr")
        words = [str(scratch) if it == SCRATCH else it for it in protocol["arguments"]]
        with open(paths[0], "wb") as out, open(paths[1], "wb") as err:
            process = subprocess.Popen([*first, program, *words], cwd=folder, env=ENVIRONMENT, stdin=subprocess.DEVNULL,
                                       stdout=out, stderr=err, preexec_fn=prepare, start_new_session=True)
            try:
                status = ending(process.wait(TIMEOUT))
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                status = "timeout"
        return {"ending": status, "stdout": paths[0].read_bytes(), "stderr": paths[1].read_bytes()}


def host():
    pages = os.sysconf("SC_PAGE_SIZE")
    return {"system": platform.system(), "release": platform.release(), "machine": platform.machine(), "page": pages,
            "user": os.getuid()}


def encoded(result):
    return {key: base64.b64encode(it).decode() if isinstance(it, bytes) else it for key, it in result.items()}


def decoded(result):
    return result | {key: base64.b64decode(result[key]) for key in ("stdout", "stderr")}


def run_cases(programs, cases, runs, jobs, without=()):
    """Every distinct result of `runs` runs. A program with more than one isn't deterministic."""
    def one(case):
        program = (programs / case["label"]).resolve()
        row = {"label": case["label"]}
        if not program.is_file():
            return row | {"missing": True}
        row["sha256"] = digest(program.read_bytes())
        for name in PROTOCOLS:
            seen = []
            for _ in range(runs):
                result = encoded(execute(program, case["protocols"][name], without))
                if result not in seen:
                    seen.append(result)
            row[name] = seen
        return row

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        return list(pool.map(one, cases))


def run(args):
    cases = load(args.cases)["cases"]
    without = refused(cases)
    rows = run_cases(args.programs.resolve(), cases, args.runs, args.jobs, without)
    record = {"host": host() | {"refused_limits": without}, "runs": args.runs, "programs": rows}
    write_json(args.result, record, rows=("programs",))
    missing = sum("missing" in it for it in rows)
    print(f"ran {len(rows) - missing} programs {args.runs} times under each protocol, {missing} missing")


# The manifest


def pin(root, path):
    data = (root / path).read_bytes()
    return {"path": path, "sha256": digest(data)}


def expected_file(case, protocol, stream):
    name = case["id"] + ("" if protocol == "declared" else ".bare")
    return f"expected/{name}.{stream}"


def survey(rattle):
    """The declared programs, and the files that Qubitpage's search finds but that no BUILD file makes a program of."""
    cases, others = [], []
    for path, package, files, programs, tests in declared.candidates(rattle):
        row = {"id": case_id(path), "label": label(path)}
        if not programs:
            others.append(row | {"why": "no BUILD file makes a program of it", "sources": [pin(rattle, path)]})
            continue
        extra = sorted({dep for it in programs.values() for dep in it.get("deps") or []} - declared.STD)
        wanted = {json.dumps([it["status"], it.get("output"), it.get("input"), it["arguments"], it["variables"],
                              it["signal"], it["ulimits"]]) for it in tests.values()}
        if len(wanted) != 1:
            raise SystemExit(f"{path}: its tests don't agree")
        status, output, given, arguments, variables, sent, caps = json.loads(wanted.pop())
        if given or variables or sent:
            raise SystemExit(f"{path}: it needs an input, a variable or a signal, which no protocol gives")
        listed = sorted({it for program in programs.values() for it in declared.sources(files, package, program)})
        fixture = [pin(rattle, f"{package}/{output}")] if output else []
        cases.append(row | {
            "tests": sorted(f"//{package}:{it}" for it in tests),
            "sources": [pin(rattle, it) for it in listed],
            "other_crates": extra,
            "upstream": {"status": status, "stdout": fixture[0] if fixture else None},
            "protocols": {
                "bare": {"arguments": [], "ulimits": ["-s 8192"]},
                "declared": {"arguments": arguments or [SCRATCH], "ulimits": caps},
            },
        })
    return cases, others


def freeze(args):
    upstream = args.upstream.resolve()
    rattle = upstream / "rattle"
    built = load(args.built)
    reasons = {it["path"]: it for it in built["programs"]}
    cases, others = survey(rattle)
    results = [load(it) for it in args.results]
    shutil.rmtree(HERE / "expected", ignore_errors=True)
    frozen = []
    for case in cases:
        rows = [next(it for it in result["programs"] if it["label"] == case["label"]) for result in results]
        if any("missing" in it for it in rows):
            reason = next(it for path, it in reasons.items() if label(path) == case["label"])["reason"]
            extra = case["other_crates"]
            others.append({"id": case["id"], "label": case["label"],
                           "why": f"needs {', '.join(extra)}" if extra else reason.splitlines()[0],
                           "sources": case["sources"]})
            continue
        # The build links all of `std`'s crates, and that is enough even for one that names another of them.
        del case["other_crates"]
        stdout = case["upstream"]["stdout"]
        fixtures = {stdout["sha256"]: f"rattle/{stdout['path']}"} if stdout else {}
        case["expect"] = {}
        for protocol in reversed(PROTOCOLS):
            seen = []
            for row in rows:
                seen += [it for it in row[protocol] if it not in seen]
            if len(seen) != 1:
                raise SystemExit(f"{case['id']}: {len(seen)} results under {protocol}")
            result, expect = decoded(seen[0]), {"ending": seen[0]["ending"]}
            for stream in ("stdout", "stderr"):
                data = result[stream]
                expect[stream] = {"sha256": digest(data), "size": len(data)}
                if data and digest(data) not in fixtures:
                    fixtures[digest(data)] = name = expected_file(case, protocol, stream)
                    (HERE / name).parent.mkdir(parents=True, exist_ok=True)
                    (HERE / name).write_bytes(data)
                if data:
                    expect[stream]["file"] = fixtures[digest(data)]
            case["expect"][protocol] = expect
        frozen.append(case)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=upstream, check=True, capture_output=True, text=True)
    write_json(MANIFEST, {
        "upstream": {"repository": "https://github.com/anthropics/rattle", "commit": commit.stdout.strip()},
        "reference": {"compiler": built["compiler"], "hosts": [it["host"] for it in results],
                      "runs": sum(it["runs"] for it in results)},
        "stdin": {"sha256": digest(b""), "size": 0},
        "environment": ENVIRONMENT,
        "cases": frozen,
        "left_out": sorted(others, key=lambda it: it["id"]),
    }, rows=("cases", "left_out"))
    print(f"froze {len(frozen)} cases, left out {len(others)}")


def expected_bytes(entry, root):
    if not entry["size"]:
        return b""
    path = entry["file"]
    return ((root / path) if path.startswith("rattle/") else (HERE / path)).read_bytes()


def check(args):
    """The sources and fixtures of a checkout, and the recorded outputs, against the manifest."""
    manifest, rattle = load(MANIFEST), args.rattle.resolve()
    wrong, files = [], 0
    if len({it["label"] for it in manifest["cases"]}) != len(manifest["cases"]):
        wrong.append("two cases share a label")
    for case in manifest["cases"] + manifest["left_out"]:
        stdout = case.get("upstream", {}).get("stdout")
        for entry in case["sources"] + ([stdout] if stdout else []):
            files += 1
            path = rattle / entry["path"]
            if not path.is_file() or digest(path.read_bytes()) != entry["sha256"]:
                wrong.append(f"{case['id']}: {entry['path']} differs")
    for case in manifest["cases"]:
        for protocol in PROTOCOLS:
            for stream in ("stdout", "stderr"):
                files += 1
                entry = case["expect"][protocol][stream]
                try:
                    data = expected_bytes(entry, rattle.parent)
                except OSError:
                    data = None
                if data is None or (len(data), digest(data)) != (entry["size"], entry["sha256"]):
                    wrong.append(f"{case['id']}: the {protocol} {stream} differs")
        expect, upstream = case["expect"]["declared"], case["upstream"]
        stdout = upstream["stdout"]["sha256"] if upstream["stdout"] else digest(b"")
        if (shell_status(expect["ending"]), expect["stdout"]["sha256"]) != (upstream["status"], stdout):
            wrong.append(f"{case['id']}: the declared run isn't what upstream's test wants")
    ids = {it["id"] for it in manifest["cases"]}
    with open(HERE / "codex.tsv", encoding="utf-8") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["case"] != "-" and row["case"] not in ids:
                wrong.append(f"codex.tsv: no case {row['case']}")
    found = {path for path, *_ in declared.candidates(rattle)}
    known = {it["path"] for case in manifest["cases"] + manifest["left_out"] for it in case["sources"]}
    new = sorted(found - known)
    print("\n".join(wrong) or f"{len(manifest['cases'])} cases: all {files} files are as frozen")
    if new:
        print(f"{len(new)} programs of this checkout aren't in the set: {', '.join(new)}")
    return bool(wrong)


# Comparing


def same(case, protocol, result, normalized):
    expect = case["expect"][protocol]
    wanted, got = expect["ending"], result["ending"]
    if normalized:
        wanted, got = ENDINGS.get(wanted, wanted), ENDINGS.get(got, got)
    streams = [it for it in ("stdout", "stderr") if digest(result[it]) != expect[it]["sha256"]]
    return ([f"{result['ending']}, not {expect['ending']}"] if wanted != got else []) + streams


def compare(args):
    manifest, record = load(MANIFEST), load(args.result)
    rows = {it["label"]: it for it in record["programs"]}
    if not {it["label"] for it in manifest["cases"]} <= set(rows):
        raise SystemExit("the record isn't of this set")
    totals, failed = collections.Counter(), False
    for option in record["host"].get("refused_limits", []):
        held = [it["id"] for it in manifest["cases"] if option in it["protocols"]["declared"]["ulimits"]]
        print(f"this host doesn't take `ulimit {option}`, which {len(held)} cases ask for")
    for protocol in PROTOCOLS:
        for case in manifest["cases"]:
            row = rows[case["label"]]
            if "missing" in row:
                totals[protocol, "missing"] += 1
                continue
            results = [decoded(it) for it in row[protocol]]
            raw, normalized = ([it for result in results for it in same(case, protocol, result, mode)] for mode in (False, True))
            totals[protocol, "raw"] += not raw
            totals[protocol, "normalized"] += not normalized
            if raw or len(results) > 1:
                note = "" if normalized else " (the same once normalized)"
                many = f", {len(results)} different runs" if len(results) > 1 else ""
                print(f"{protocol} {case['id']}: {', '.join(raw)}{many}{note}")
            failed |= bool(raw) or len(results) > 1
        n = len(manifest["cases"])
        print(f"{protocol}: {totals[protocol, 'raw']} of {n} the same raw, "
              f"{totals[protocol, 'normalized']} normalized, {totals[protocol, 'missing']} missing")
        failed |= bool(totals[protocol, "missing"])
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)

    def command(name, function, *paths):
        made = commands.add_parser(name)
        made.set_defaults(function=function)
        for path in paths:
            made.add_argument(path, type=Path)
        return made

    command("check", check, "rattle")
    command("build", build, "compiler", "rattle", "out").add_argument("--jobs", type=int, default=os.cpu_count())
    running = command("run", run, "programs", "result")
    running.add_argument("--runs", type=int, default=1)
    running.add_argument("--jobs", type=int, default=os.cpu_count())
    running.add_argument("--cases", type=Path, default=MANIFEST, help="the cases.json of a build, to make a manifest")
    command("compare", compare, "result")
    command("freeze", freeze, "upstream", "built").add_argument("results", type=Path, nargs="+")
    args = parser.parse_args()
    return args.function(args)


if __name__ == "__main__":
    sys.exit(main())
