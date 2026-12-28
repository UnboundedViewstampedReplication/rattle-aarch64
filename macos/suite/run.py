#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the programs of rattle/tests on this Mac with the baseline, Quick and O3 generators.

  python3 -B macos/suite/run.py libraries --kit PREFIX --into DIR
  python3 -B macos/suite/run.py run --kit PREFIX --libraries DIR --results FILE [--shard I/N]
  python3 -B macos/suite/run.py report --libraries DIR --results FILE... [--write FILE]

`libraries` compiles the seven standard crates once for each generator. `run` adds one line per program and generator to FILE and skips what is already there.
`report` requires every program to have at most one line per generator, counts the rest as not
run, and checks that passes, failures, skips and unrun add up to the number of programs."""

import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "observe"))
import common  # noqa: E402
import programs  # noqa: E402

MODES = {"baseline": ["--baseline"], "quick": [], "o3": ["-O3"]}
OUTCOMES = ("pass", "fail", "skip", "not run")
NOTE = re.compile(r"note: `.+` is left to the baseline generator \(")
SIZES = ("stack_size", "table_space", "foreign_stack")
ULIMITS = ["-s 8192"]


class Skip(Exception):
    pass


def reason_to_skip(program):
    if program["package"] == "tests/config" and program["name"].startswith(("large_code",
                                                                            "large_data")):
        return "builds an executable of over 2 GiB, which the tests run only when named"
    if program.get("processor"):
        return "needs an x86-64 processor"
    if program.get("cc_deps") is not None or program.get("rust_deps") is not None:
        return "calls C or Rust, which needs a Linux toolchain"
    if program["kind"] == "joined":
        return "joins a library to a foreign image"
    if "crate_env" in program:
        return "uses crate_env"
    return None


def copy_sources(packages, work):
    for package in sorted(packages):
        shutil.copytree(programs.REPO / package, work / package, dirs_exist_ok=True,
                        symlinks=False)


def below(name):
    """The standard crates under one, dependencies first."""
    seen = []

    def visit(key):
        for dep in common_library()[key]:
            visit(dep)
            if dep not in seen:
                seen.append(dep)

    visit(name)
    return seen


def compile_libraries(prefix, into):
    """Each standard crate's interface, bodies and object for each generator, and its notes."""
    share = prefix / "share/rattle/library"
    crates = common_library()
    order = sorted(crates, key=lambda name: len(below(name)))
    for mode, flags in MODES.items():
        folder = into / mode
        folder.mkdir(parents=True, exist_ok=True)
        for name in order:
            def step(what, output, *rest, source=True):
                done = subprocess.run(
                    [str(w) for w in (prefix / "bin/rattle-host", what, "--crate-name", name,
                                      "--output", folder / output, "--library-crates",
                                      ",".join(crates), *rest,
                                      *([share / name / "src/lib.rt"] if source else []))],
                    capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL)
                common.need(done.returncode == 0, f"{what} {name}: {first_error(done.stderr)}")
                return done.stderr

            given = [w for dep in below(name) for w in
                     ("--interface", folder / f"{dep}.rti",
                      "--codegen-interface", folder / f"{dep}.rtc")]
            step("interface", f"{name}.rti", *given, "--codegen-output", folder / f"{name}.rtc")
            step("bodies", f"{name}.rtb", *given, "--export-output", folder / f"{name}.rtg")
            if mode == "baseline":
                said = step("object", f"{name}.rto", *given, *flags)
            else:
                # Takes the crate's bodies and, of the crates below, what Quick copies from
                # them (.rtg) or O3 reads of them (.rtb).
                suffix = "rtg" if mode == "quick" else "rtb"
                said = step("object", f"{name}.rts", *flags, "--notes", folder / f"{name}.rtb",
                            *[folder / f"{dep}.{suffix}" for dep in below(name)], source=False)
            (folder / f"{name}.notes").write_text(said)
            print(mode, name, "compiled", flush=True)


def build(tools, program, libraries, mode, work):
    """The Mac program, and how many functions the compiler left to the baseline."""
    prefix, native, compiled = tools
    try:
        lines, packages, conditions = programs.manifest(program, libraries)
    except ValueError as error:
        raise Skip(str(error)) from None
    copy_sources(packages, work)
    crates = [(name, compiled / mode / f"{name}.rti", deps)
              for name, deps in common_library().items()]
    crates += [(name, work / path, deps) for name, path, deps in lines]
    image = work / "program.elf"
    command = [prefix / "bin/rattle-host", "build", "--unproved", "--target", "aarch64-linux",
               "--library-crates", ",".join(common_library()), "--crate-name", lines[-1][0],
               "--output", image, "--notes", *MODES[mode], *conditions]
    for size in SIZES:
        if program.get(size):
            command += ["--" + size.replace("_", "-"), str(program[size])]
    command += [f"{name}=" + ",".join([str(path), *deps]) for name, path, deps in crates]
    built = subprocess.run([str(c) for c in command], cwd=work, capture_output=True, text=True,
                           timeout=1200, stdin=subprocess.DEVNULL)
    if built.returncode:
        raise common.Failed("build: " + first_error(built.stderr))
    linked = subprocess.run([native, "--image", image, "-o", work / "program"],
                            capture_output=True, text=True, timeout=600)
    if linked.returncode:
        raise common.Failed("link: " + first_error(linked.stderr))
    return work / "program", len(NOTE.findall(built.stderr))


def common_library():
    sys.path.insert(0, str(HERE.parent))
    import cross
    return cross.LIBRARY


def first_error(said):
    lines = [line for line in said.splitlines() if "error" in line]
    return (lines[0] if lines else (said.strip().splitlines() or ["nothing"])[-1])[:200]


def data_file(program, name, work):
    """A file of the program's package, or the one that a genrule of its BUILD file writes."""
    name = name.removeprefix(":")
    if name not in program["generated"]:
        return programs.REPO / program["package"] / name
    folder = work / "generated"
    folder.mkdir(exist_ok=True)
    outs, cmd = program["generated"][name]
    for out in outs:
        cmd = cmd.replace(f"$(location {out})", str(folder / out))
    common.run("/bin/bash", "-c", cmd)
    return folder / name


def execute(program, binary, work):
    """Runs it as rattle/tests/defs.bzl's run test does, and compares status and output."""
    scratch = work / "scratch"
    scratch.mkdir()
    wanted_limits = program.get("ulimits", ULIMITS)
    for limit in wanted_limits:
        if subprocess.run(["/bin/sh", "-c", f"ulimit {limit}"], capture_output=True).returncode:
            raise Skip(f"needs `ulimit {limit}`, which macOS refuses")
    limits = "".join(f"ulimit {limit} || exit 120\n" for limit in wanted_limits)
    arguments = [str(a) for a in program.get("arguments", [])] or [str(scratch)]
    given = data_file(program, program["input"], work) if program.get("input") else Path(os.devnull)
    output = scratch / "output"
    environment = {**os.environ, **program.get("variables", {}), "TEST_TMPDIR": str(scratch)}
    with given.open("rb") as source, output.open("wb") as sink:
        process = subprocess.Popen(
            ["/bin/sh", "-c", limits + 'exec "$0" "$@"', str(binary), *arguments], stdin=source,
            stdout=sink, stderr=subprocess.PIPE, cwd=scratch, env=environment,
            start_new_session=True)
        try:
            if program.get("signal"):
                while not output.stat().st_size and process.poll() is None:
                    time.sleep(0.01)
                process.send_signal(getattr(signal, "SIG" + program["signal"]))
            _, errors = process.communicate(timeout=180)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise common.Failed("ran for more than 180 s") from None
    status = process.returncode if process.returncode >= 0 else 128 - process.returncode
    wanted = program.get("status", 0)
    if status != wanted:
        said = errors.decode(errors="replace").strip().splitlines()
        raise common.Failed(f"status {status}, not {wanted}; {said[-1][:120] if said else ''}")
    expected = data_file(program, program["output"], work).read_bytes() \
        if program.get("output") else b""
    if output.read_bytes() != expected:
        raise common.Failed("output differs")


def one(tools, program, libraries, mode):
    entry = {"program": program["label"], "mode": mode, "fallbacks": 0}
    with common.scratch() as work:
        work = work.resolve()
        try:
            if why := reason_to_skip(program):
                raise Skip(why)
            binary, entry["fallbacks"] = build(tools, program, libraries, mode, work)
            execute(program, binary, work)
            entry["outcome"] = "pass"
        except Skip as why:
            entry.update(outcome="skip", reason=str(why))
        except (common.Failed, OSError, subprocess.TimeoutExpired) as why:
            entry.update(outcome="fail", reason=str(why)[:300])
    return entry


def linker(prefix, folder):
    (folder / "bin").mkdir(parents=True)
    (folder / "bin/rattle-bootstrap").symlink_to(prefix / "bin/rattle-bootstrap")
    (folder / "lib").symlink_to(prefix / "lib")
    common.run("/bin/sh", programs.ROOT / "macos/native/build.sh", folder)
    return folder / "bin/rattle-native"


def lines_of(files):
    found = {}
    for file in files:
        if not Path(file).is_file():
            continue
        for line in Path(file).read_text().splitlines():
            entry = json.loads(line)
            key = entry["program"], entry["mode"]
            common.need(key not in found, f"two results for {key}")
            found[key] = entry
    return found


def pins(prefix):
    commit = common.run("git", "-C", programs.ROOT, "log", "-1", "--format=%h", "--",
                        "rattle/tests", "rattle/library").strip()
    compiler = hashlib.sha256((prefix / "bin/rattle-host").read_bytes()).hexdigest()
    return {"host": common.host(), "compiler": compiler, "programs": commit}


def run(arguments):
    prefix = common.kit(arguments.kit)
    listed, libraries = programs.declared()
    if arguments.only:
        listed = [p for p in listed if re.search(arguments.only, p["label"])]
    index, count = (int(word) for word in arguments.shard.split("/"))
    done = lines_of([arguments.results])
    with common.scratch() as folder, open(arguments.results, "a") as results:
        native = linker(prefix, folder / "linker")
        for mode in arguments.modes.split(","):
            for program in listed[index::count]:
                if (program["label"], mode) not in done:
                    entry = one((prefix, native, arguments.libraries.resolve()), program,
                                libraries, mode)
                    print(json.dumps({**entry, "pins": pins(prefix)}), file=results, flush=True)


def table(listed, found):
    """The counts for each generator. Every program is in exactly one column."""
    labels = [p["label"] for p in listed]
    common.need(len(set(labels)) == len(labels), "a program is listed twice")
    strays = [key for key in found if key[0] not in set(labels)]
    common.need(not strays, f"results for programs that aren't listed: {strays[:3]}")
    rows = {}
    for mode in MODES:
        counts = collections.Counter(
            found[label, mode]["outcome"] if (label, mode) in found else "not run"
            for label in labels)
        common.need(sum(counts[o] for o in OUTCOMES) == len(labels),
                    f"{mode}: the counts don't add up to {len(labels)}")
        mine = [found[label, mode] for label in labels if (label, mode) in found]
        rows[mode] = (counts, sum(e["fallbacks"] for e in mine),
                      sum(bool(e["fallbacks"]) for e in mine))
    return rows


def library_fallbacks(folder):
    """Functions of the standard crates that each generator left to the baseline."""
    return {mode: sum(len(NOTE.findall((folder / mode / f"{name}.notes").read_text()))
                      for name in common_library()) for mode in MODES}


def report(arguments):
    listed, _ = programs.declared()
    found = lines_of(arguments.results)
    rows = table(listed, found)
    seen = {json.dumps(e["pins"], sort_keys=True) for e in found.values()}
    common.need(len(seen) == 1, f"results from different compilers, programs or Macs: {seen}")
    pinned = json.loads(seen.pop())
    out = [pinned["host"], f"compiler: rattle-host sha256 {pinned['compiler']}",
           f"programs: {len(listed)}, rattle/tests and rattle/library at {pinned['programs']}", "",
           f"{'':10}" + "".join(f"{o:>9}" for o in OUTCOMES)
           + f"{'total':>9}{'fallbacks':>12}{'programs':>10}"]
    for mode, (counts, fallbacks, having) in rows.items():
        out.append(f"{mode:10}" + "".join(f"{counts[o]:>9}" for o in OUTCOMES)
                   + f"{len(listed):>9}{fallbacks:>12}{having:>10}")
    out += ["", "fallbacks above are in the programs' own crates and what they copy from libraries;",
            "in the compiled standard crates, counted once: "
            + ", ".join(f"{m} {n}" for m, n in library_fallbacks(arguments.libraries).items())]
    both = [p["label"] for p in listed
            if all(found.get((p["label"], m), {}).get("outcome") == "pass" for m in MODES)]
    out += ["", f"passing in all three: {len(both)}"]
    for outcome in ("fail", "skip"):
        out += ["", f"{outcome}:"]
        for label in [p["label"] for p in listed]:
            mine = {m: found[label, m] for m in MODES if found.get((label, m), {}).get("outcome") == outcome}
            if mine:
                reasons = dict.fromkeys(e["reason"] for e in mine.values())
                out.append(f"  {label} [{' '.join(mine)}] " + " | ".join(reasons))
    out += ["", "not run:"]
    out += [f"  {p['label']} [{m}]" for m in MODES for p in listed
            if (p["label"], m) not in found]
    # Control: a result dropped from the counts has to show as not run, not vanish.
    if found:
        key = next(iter(found))
        without = table(listed, {k: v for k, v in found.items() if k != key})
        common.need(without[key[1]][0]["not run"] == rows[key[1]][0]["not run"] + 1,
                    "a missing result doesn't show as not run")
    text = "\n".join(line[:250] for line in out) + "\n"
    text = re.sub(r"(/private)?/var/folders/[^ :`'\"]+/rattle-observe-[^/ ]+/", "", text)
    print(text if not arguments.write else "\n".join(text.splitlines()[:10]))
    if arguments.write:
        Path(arguments.write).write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("libraries")
    make.add_argument("--kit")
    make.add_argument("--into", type=Path, required=True)
    one_ = commands.add_parser("run")
    one_.add_argument("--libraries", type=Path, required=True)
    one_.add_argument("--kit")
    one_.add_argument("--shard", default="0/1")
    one_.add_argument("--modes", default=",".join(MODES))
    one_.add_argument("--only", help="run only the programs whose name matches")
    one_.add_argument("--results", required=True)
    two = commands.add_parser("report")
    two.add_argument("--libraries", type=Path, required=True)
    two.add_argument("--results", nargs="+", required=True)
    two.add_argument("--write")
    arguments = parser.parse_args()
    try:
        if arguments.command == "libraries":
            compile_libraries(common.kit(arguments.kit), arguments.into.resolve())
        else:
            (run if arguments.command == "run" else report)(arguments)
    except common.Failed as failure:
        sys.exit(f"FAIL: {failure}")


if __name__ == "__main__":
    main()
