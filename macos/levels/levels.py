#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the common comparison set on a Mac at more than one optimization level, and compare each with x86-64 Linux.

  levels.py build COMPILER OUT     build every program at each level, as a signed Mac program, or on Linux as
                                   the Linux program that the compiler writes
  levels.py run OUT                run every program as the set's manifest says
  levels.py collect OUT RESULTS    write a folder with the raw results and what each build said
  levels.py compare [RESULTS]      compare the raw results with the manifest, and write summary.json
  levels.py record LEVEL FILE      one level in the form that arm64-evidence/common/corpus.py reads

`build` and `run` go on where an earlier one stopped.
"""
import argparse
import base64
import collections
import concurrent.futures
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RATTLE = ROOT / "rattle"
sys.path[:0] = [str(ROOT / "arm64-evidence/common"), str(HERE.parent / "optimizer"), str(HERE.parent)]
import corpus
import cross
import mir_replay
import validate

RESULTS = HERE / "results"
# The levels to compare. `quick` is what the compiler does without an option.
LEVELS = {"baseline": ("--baseline",), "quick": (), "o3": ("-O3",)}
COMPARED = ("baseline", "o3")
# What a crate above reads of one below, apart from its source: O3 may copy anything, and Quick what `export` gives.
BODIES = {"quick": "rtg", "o3": "bodies"}
NOTE = re.compile(r"^note: `(.+?)` (.+) \((.+)\)$", re.MULTILINE)
LEFT = "is left to the baseline generator"
# `stp x29, x30, [sp, #-16]!` and `mov x29, sp`, which start every function of the baseline generator. Quick's never
# start so, nor do the routines that the linker adds at every level, such as `_start` and `_table_0`.
FRAME = struct.pack("<2I", 0xA9BF7BFD, 0x910003FD)
# O3's wrappers of shared code start so too (`assemble` in o3/lowering/src/shared/wrapper.rt). They end with
# `mov x6, x29`, a call of the body, `mov sp, x29`, `ldp x29, x30, [sp], #16` and `ret`. More `ret`s fill them up to a
# multiple of 16, where the body starts.
GIVE_FRAME, CALL, RETURN = 0xAA1D03E6, 0x94000000, 0xD65F03C0
CLOSE_FRAME = (0x910003BF, 0xA8C17BFD, RETURN)
# Where a call through a pointer enters. The baseline generator writes all of them, at every level.
THUNK = ".thunk"
STREAMS = ("stdout", "stderr")
# A socket's path has 104 bytes on macOS, so the folders of the runs have to be short, as they are on Linux.
SHORT = "/private/tmp"


class Failed(Exception):
    """A step that ended with an error: its name, and what it said."""


def save(path, value):
    """An interrupted run leaves either the whole file or none."""
    spare = path.with_name(path.name + ".part")
    spare.write_text(json.dumps(value) + "\n", encoding="utf-8")
    spare.replace(path)


# Building


class Compiler:
    def __init__(self, path, out):
        self.path, self.out, self.parts = path, out, out / "library"

    def step(self, kind, name, output, *args, cwd=RATTLE):
        """What the step said. The notes of an optimizer are all that it says if it succeeds."""
        command = [self.path, kind, "--library-crates", ",".join(corpus.LIBRARY), "--crate-name", name,
                   "--threads", "1", "--output", output, *args]
        done = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=3600)
        said = done.stderr.decode(errors="replace")
        if done.returncode or not output.is_file():
            raise Failed(kind, said.strip() or f"the compiler ended with {corpus.ending(done.returncode)}")
        return said

    def interfaces(self, deps):
        return [word for dep in deps for word in ("--interface", self.parts / f"{dep}.interface",
                                                  "--codegen-interface", self.parts / f"{dep}.rtc")]

    def object(self, name, level, output, root, deps, bodies, below, cwd):
        """Returns the notes, and why strict O3 refused if it did."""
        if level == "baseline":
            return self.step("object", name, output, *LEVELS[level], *self.interfaces(deps), root, cwd=cwd), None
        given = ["--notes", *LEVELS[level], bodies, *(self.parts / f"{it}.{BODIES[level]}" for it in below)]
        if level == "o3":
            try:
                return self.step("object", name, output, "--no-fallback", *given, cwd=cwd), None
            except Failed as error:
                return self.step("object", name, output, *given, cwd=cwd), error.args[1]
        return self.step("object", name, output, *given, cwd=cwd), None

    def library(self, levels):
        """The same command lines as `corpus.py build`, so that a panic in the library names the same file."""
        self.parts.mkdir(exist_ok=True)
        for name in corpus.LIBRARY:
            root, deps = f"library/{name}/src/lib.rt", corpus.library_dependencies(RATTLE, name)
            bodies = self.parts / f"{name}.bodies"
            if not (self.parts / f"{name}.front.json").exists():
                self.step("interface", name, self.parts / f"{name}.interface", *self.interfaces(deps),
                          "--codegen-output", self.parts / f"{name}.rtc", root)
                self.step("bodies", name, bodies, *self.interfaces(deps),
                          "--export-output", self.parts / f"{name}.rtg", root)
                save(self.parts / f"{name}.front.json", {})
            below = corpus.LIBRARY[:corpus.LIBRARY.index(name)]
            for level in levels:
                about = self.parts / f"{name}.{level}.json"
                if not about.exists():
                    output = self.parts / f"{name}.{level}"
                    said, refusal = self.object(name, level, output, root, deps, bodies,
                                                [it for it in below if it in reached(name)], RATTLE)
                    save(about, {"crate": name, "second_try": refusal, "notes": notes(said)})
                    print("library", level, name, flush=True)

    def left(self, level):
        """The library's functions that this level leaves to the baseline generator."""
        return set().union(*(left_in(corpus.load(self.parts / f"{it}.{level}.json")["notes"])
                             for it in corpus.LIBRARY))

    def program(self, case, level):
        """Builds one program from its unchanged source, and returns what is worth knowing of the build."""
        name, source = case["label"], RATTLE / main_file(case)
        given = hashlib.sha256()
        for it in case["sources"]:
            given.update(f"{it['path']}\0".encode() + hashlib.sha256((RATTLE / it["path"]).read_bytes()).digest())
        row = {"label": name, "built": False, "inputs": given.hexdigest()}
        work = self.out / "work" / f"{level}-{name}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        # The file's own folder is the current one, so a panic names the file as in the frozen results.
        elf, image, linked = work / "program.elf", work / "program.s", work / "program"
        try:
            if level != "baseline":
                self.step("bodies", name, work / "program.bodies", *self.interfaces(("core", "std")), source.name,
                          cwd=source.parent)
            said, refusal = self.object(name, level, work / "program.object", source.name, ("core", "std"),
                                        work / "program.bodies", corpus.LIBRARY, source.parent)
            self.step("link", name, elf, "--unproved", work / "program.object",
                      *(self.parts / f"{it}.{level}" for it in corpus.LIBRARY), cwd=work)
            if platform.system() == "Darwin":
                command("translate", [self.out / "translator", elf, image])
                cross.check_image(image)
                command("link for the Mac", ["/bin/sh", cross.LINK, image, linked])
            else:
                shutil.copy(elf, linked)
                linked.chmod(0o755)
        except (Failed, subprocess.TimeoutExpired, ValueError) as error:
            step, reason = error.args if isinstance(error, Failed) else (type(error).__name__, str(error))
            shutil.rmtree(work)
            return row | {"step": step, "reason": reason[:2000]}
        row |= {"built": True, "elf": corpus.digest(elf.read_bytes()), "second_try": refusal, "notes": notes(said)}
        if platform.system() == "Darwin":
            row["mach_o"] = corpus.digest(linked.read_bytes())
            # Counting the baseline generator's functions reads AArch64 code.
            row |= functions(elf, name, level, left_in(row["notes"]) | self.left(level))
        linked.replace(self.out / "programs" / level / name)
        shutil.rmtree(work)
        return row


def reached(name):
    """Every library crate that this one uses, also through others."""
    deps = corpus.library_dependencies(RATTLE, name)
    return set(deps).union(*(reached(it) for it in deps))


def main_file(case):
    """The source that Qubitpage's name for the program comes from. A program can have other files too."""
    found, = [it["path"] for it in case["sources"] if corpus.label(it["path"]) == case["label"]]
    return found


def command(name, words):
    done = subprocess.run(words, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900)
    if done.returncode:
        raise Failed(name, done.stderr.strip() or f"exit {done.returncode}")


def notes(said):
    """What the optimizer gave up on: [function, what its code loses, why]."""
    return [list(it) for it in NOTE.findall(said)]


def left_in(rows):
    return {name for name, loss, _ in rows if loss == LEFT}


def wraps(code, address):
    """Whether a function is O3's wrapper of shared code, with the body that it calls."""
    words = struct.unpack(f"<{len(code) // 4}I", code)
    close = next((n for n in range(2, len(words)) if words[n:n + 3] == CLOSE_FRAME), len(words))
    body = close + 3
    body += -(address // 4 + body) % 4
    return (body < len(words) and words[close - 2:close] == (GIVE_FRAME, CALL + body - (close - 1))
            and set(words[close + 3:body]) <= {RETURN})


def functions(elf, crate, level, noted):
    """The functions that are in the program, its own and the library's, and which the baseline generator made.

    A note can name code that the program then doesn't have, such as the shared copy of a generic function. So a
    function only counts if it is there and starts as that generator's do, and isn't one of O3's wrappers."""
    data = elf.read_bytes()
    found = [(name, data.startswith(FRAME, at) and data[at:at + size], address)
             for name, address, size, at in validate._functions(data)]
    rest = [it for it in found if not it[0].endswith(THUNK)]
    own = [it for it in rest if it[0].startswith(crate + "::")]
    about = {"own_functions": len(own), "library_functions": len(rest) - len(own), "thunks": len(found) - len(rest)}
    framed = [it for it in rest if it[1]]
    if level == "baseline":
        return about | {"framed": len(framed)}
    others = sorted(name for name, code, address in framed if not wraps(code, address))
    # A copy for some type arguments has a number after its name.
    left = [name for name in others if name in noted or name.partition("#")[0] in noted]
    return about | {"left": left, "wrappers": len(framed) - len(others),
                    "other_framed": [name for name in others if name not in left]}


def enough_disk(out, least):
    free = shutil.disk_usage(out).free / 1e9
    if free < least:
        raise SystemExit(f"stopped: {free:.1f} GB of disk are left, and the limit is {least} GB")


def each(kind, args, one):
    """Does the cases of all levels that have no file yet."""
    cases = corpus.load(corpus.MANIFEST)["cases"]
    if args.only:
        cases = [it for it in cases if re.search(args.only, it["id"])]
    for level in args.levels:
        for folder in (kind, "programs"):
            (args.out / folder / level).mkdir(parents=True, exist_ok=True)
    left = [(level, case) for case in cases for level in args.levels
            if not (args.out / kind / level / f"{case['label']}.json").exists()]
    print(f"{kind}: {len(left)} of {len(cases) * len(args.levels)} left", flush=True)

    def do(item):
        enough_disk(args.out, args.disk)
        level, case = item
        row = one(level, case)
        if row is not None:
            save(args.out / kind / level / f"{case['label']}.json", row)
        return level, case, row

    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        waiting = [pool.submit(do, it) for it in left]
        try:
            for number, it in enumerate(concurrent.futures.as_completed(waiting), 1):
                yield number, len(left), *it.result()
        finally:
            for it in waiting:
                it.cancel()


def build(args):
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    compiler = Compiler(args.compiler.resolve(strict=True), args.out)
    about = {"compiler": corpus.digest(compiler.path.read_bytes()), "sources": tree()}
    pin = args.out / "compiler.json"
    if pin.exists() and corpus.load(pin) != about:
        raise SystemExit("this folder is from another compiler or other sources")
    if platform.system() == "Darwin" and not (args.out / "translator").exists():
        mir_replay.translator(args.out)
    save(pin, about)
    enough_disk(args.out, args.disk)
    compiler.library(args.levels)
    failed = 0
    for number, count, level, case, row in each("build", args, lambda level, case: compiler.program(case, level)):
        failed += not row["built"]
        print(f"{number}/{count} {level} {case['id']}: " + ("built" if row["built"] else
              f"{row['step']} failed: {row['reason'].splitlines()[0]}"), flush=True)
    print(f"{failed} failed")


def tree():
    """The version of the compiler's folder in this checkout, which has to be clean."""
    def git(*words):
        return subprocess.run(["git", *words], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", "rattle"):
        raise SystemExit("commit or undo the changes in rattle/ first")
    return git("rev-parse", "HEAD:rattle")


# Running


EXC_MASK_CRASH = 1 << 10
EXCEPTION_DEFAULT, MACH_EXCEPTION_CODES, THREAD_STATE_NONE = 1, 0x80000000, 5
MACH_PORT_RIGHT_RECEIVE, MACH_MSG_TYPE_MAKE_SEND, MACH_MSG_TYPE_MOVE_SEND_ONCE = 1, 20, 18
MACH_SEND_MSG, MACH_RCV_MSG, MACH_RCV_TIMEOUT, MACH_RCV_TIMED_OUT = 1, 2, 0x100, 0x10004003


@contextlib.contextmanager
def no_crash_reports():
    """Keeps macOS from writing a report for each program that a signal ends.

    A process that dies of a signal first tells its exception port, and macOS makes a report only if none answers.
    Programs inherit the port of this process. They are neither traced nor slowed, and still end by the signal.
    """
    if platform.system() != "Darwin":
        yield collections.Counter()
        return
    system = ctypes.CDLL(None)
    system.mach_msg.argtypes = [ctypes.c_void_p, ctypes.c_int32, *[ctypes.c_uint32] * 5]
    me, port = ctypes.c_uint32.in_dll(system, "mach_task_self_"), ctypes.c_uint32()

    def must(status):
        if status:
            raise OSError(f"mach error {status:#x}")

    must(system.mach_port_allocate(me, MACH_PORT_RIGHT_RECEIVE, ctypes.byref(port)))
    must(system.mach_port_insert_right(me, port, port, MACH_MSG_TYPE_MAKE_SEND))
    answered, ended = collections.Counter(), threading.Event()

    def answer():
        message = ctypes.create_string_buffer(4096)
        while not ended.is_set():
            status = system.mach_msg(message, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, len(message), port, 200, 0)
            if status & 0xFFFFFFFF == MACH_RCV_TIMED_OUT:
                continue
            must(status)
            _, _, reply_to, _, _, number = struct.unpack_from("<5Ii", message)
            thread, = struct.unpack_from("<I", message, 28)
            task, = struct.unpack_from("<I", message, 40)
            # The answer is a header, eight bytes that say how numbers are written, and 0 for success.
            reply = ctypes.create_string_buffer(struct.pack(
                "<5Ii8sI", MACH_MSG_TYPE_MOVE_SEND_ONCE, 36, reply_to, 0, 0, number + 100, message.raw[52:60], 0), 36)
            must(system.mach_msg(reply, MACH_SEND_MSG, 36, 0, 0, 0, 0))
            for right in (thread, task):
                system.mach_port_deallocate(me, right)
            answered["crashes"] += 1

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    must(system.task_set_exception_ports(me, EXC_MASK_CRASH, port,
                                         ctypes.c_uint32(EXCEPTION_DEFAULT | MACH_EXCEPTION_CODES), THREAD_STATE_NONE))
    try:
        yield answered
    finally:
        must(system.task_set_exception_ports(me, EXC_MASK_CRASH, 0,
                                             ctypes.c_uint32(EXCEPTION_DEFAULT | MACH_EXCEPTION_CODES),
                                             THREAD_STATE_NONE))
        ended.set()
        thread.join()


def host():
    about = corpus.host()
    if platform.system() == "Darwin":
        about["macos"] = platform.mac_ver()[0]
        about["chip"] = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], check=True,
                                       capture_output=True, text=True).stdout.strip()
    return about


def run(args):
    args.out = args.out.resolve(strict=True)
    if platform.system() == "Darwin":
        tempfile.tempdir = SHORT
    without = corpus.refused(corpus.load(corpus.MANIFEST)["cases"])
    about = {"host": host() | {"refused_limits": without}, "runs": args.runs}
    pin = args.out / "host.json"
    if pin.exists() and corpus.load(pin) != about:
        raise SystemExit("this folder has runs from another host, or with another number of runs")
    save(pin, about)

    def one(level, case):
        if not (args.out / "build" / level / f"{case['label']}.json").exists():
            return None
        return corpus.run_cases(args.out / "programs" / level, [case], args.runs, 1, without)[0]

    with no_crash_reports() as answered:
        for number, count, level, case, row in each("runs", args, one):
            if row is None:
                said = "not built yet"
            elif "missing" in row:
                said = "didn't build"
            else:
                said = ", ".join(f"{it} " + " or ".join(result["ending"] for result in row[it])
                                 for it in corpus.PROTOCOLS)
            print(f"{number}/{count} {level} {case['id']}: {said}", flush=True)
    print(f"{answered['crashes']} programs ended by a signal without a crash report")


# Results


def expected(entry):
    return corpus.expected_bytes(entry, ROOT)


def packed(result, expect):
    """One raw result. Its bytes are only written out if they aren't the frozen ones, which the digest shows."""
    row = {"ending": result["ending"]}
    for stream in STREAMS:
        data = base64.b64decode(result[stream])
        row[stream] = {"sha256": corpus.digest(data), "size": len(data)}
        if row[stream]["sha256"] != expect[stream]["sha256"]:
            row[stream]["base64"] = result[stream]
    return row


def unpacked(row, expect):
    result = {"ending": row["ending"]}
    for stream in STREAMS:
        entry = row[stream]
        data = base64.b64decode(entry["base64"]) if "base64" in entry else expected(expect[stream])
        if (corpus.digest(data), len(data)) != (entry["sha256"], entry["size"]):
            raise ValueError(f"a recorded {stream} doesn't have its digest")
        result[stream] = base64.b64encode(data).decode()
    return result


def collect(args):
    """raw-LEVEL.json has what the programs did, and build-LEVEL.json what the compiler said."""
    cases = corpus.load(corpus.MANIFEST)["cases"]
    about = corpus.load(args.out / "compiler.json")
    args.results.mkdir(parents=True, exist_ok=True)
    for level in args.levels:
        library = {it: corpus.load(args.out / "library" / f"{it}.{level}.json") for it in corpus.LIBRARY}
        raw, builds = [], []
        for case in cases:
            made = corpus.load(args.out / "build" / level / f"{case['label']}.json")
            ran = corpus.load(args.out / "runs" / level / f"{case['label']}.json")
            if made["built"] != ("missing" not in ran) or made["built"] and made.get("mach_o", made["elf"]) != ran["sha256"]:
                raise SystemExit(f"{level} {case['id']}: the run is of another build")
            if made["built"]:
                ran |= {it: [packed(result, case["expect"][it]) for result in ran[it]] for it in corpus.PROTOCOLS}
            raw.append(ran)
            builds.append(made)
        corpus.write_json(args.results / f"raw-{level}.json",
                          corpus.load(args.out / "host.json") | {"programs": raw}, rows=("programs",))
        corpus.write_json(args.results / f"build-{level}.json",
                          about | {"options": LEVELS[level], "library": list(library.values()), "programs": builds},
                          rows=("library", "programs"))
    print(f"wrote {args.results}")


def differences(level, record, manifest):
    """For each protocol, the cases that differ from Linux: raw, normalized, and those that differ between runs."""
    rows, found = {it["label"]: it for it in record["programs"]}, {}
    for protocol in corpus.PROTOCOLS:
        raw, normalized, unstable, missing, endings = {}, {}, {}, [], collections.Counter()
        for case in manifest["cases"]:
            row = rows[case["label"]]
            if "missing" in row:
                missing.append(case["id"])
                continue
            expect = case["expect"][protocol]
            results = [corpus.decoded(unpacked(it, expect)) for it in row[protocol]]
            for result in results:
                endings[expect["ending"], result["ending"]] += 1
            for into, mode in ((raw, False), (normalized, True)):
                wrong = sorted({it for result in results for it in corpus.same(case, protocol, result, mode)})
                if wrong:
                    into[case["id"]] = wrong
            if len(results) > 1:
                unstable[case["id"]] = len(results)
        count = len(manifest["cases"])
        found[protocol] = {
            "raw": {"same": count - len(missing) - len(raw), "of": count, "different": raw},
            "normalized": {"same": count - len(missing) - len(normalized), "of": count, "different": normalized},
            "not_built": missing, "different_between_runs": unstable,
            "endings_linux_then_mac": {f"{one} -> {other}": n for (one, other), n in sorted(endings.items())
                                       if one != other or one.startswith("signal")},
        }
    return found


def fallbacks(level, record):
    """How much of the programs the baseline generator made."""
    built = [it for it in record["programs"] if it["built"]]
    about = {it: sum(row[it] for row in built) for it in ("own_functions", "library_functions", "thunks")}
    if level == "baseline":
        return about | {"start_with_its_frame": sum(it["framed"] for it in built)}
    losses = collections.Counter(loss.split(" in `")[0] for row in built for _, loss, _ in row["notes"])
    return about | {
        "crates_that_strict_o3_refused": [it["label"] for it in built if it["second_try"]]
        + [it["crate"] for it in record["library"] if it["second_try"]],
        "programs_with_a_function_left": {it["label"]: it["left"] for it in built if it["left"]},
        "functions_left": sum(len(it["left"]) for it in built),
        "wrappers_of_shared_code": sum(it["wrappers"] for it in built),
        "notes_of_programs": dict(losses.most_common()),
        "reasons_to_leave": dict(collections.Counter(why for row in (*built, *record["library"])
                                                     for _, loss, why in row["notes"] if loss == LEFT).most_common()),
        "library_functions_noted_as_left": len(set().union(*(left_in(it["notes"]) for it in record["library"]))),
        "other_functions_that_start_like_the_baseline": {it["label"]: len(it["other_framed"]) for it in built
                                                         if it["other_framed"]},
    }


def every(results):
    """The different results of one program, in no order."""
    return frozenset(json.dumps(it, sort_keys=True) for it in results)


def summary(results, levels):
    manifest = corpus.load(corpus.MANIFEST)
    raws = {level: corpus.load(results / f"raw-{level}.json") for level in levels}
    found = {"levels": {level: differences(level, raws[level], manifest) for level in levels}}
    programs = [{it["label"]: it for it in raw["programs"]} for raw in raws.values()]
    # Whether the levels do the same as each other, whatever Linux does.
    found["levels_differ"] = {
        protocol: [case["id"] for case in manifest["cases"]
                   if len({every(it[case["label"]].get(protocol, ())) for it in programs}) > 1]
        for protocol in corpus.PROTOCOLS}
    found["normalization"] = {
        "ending_becomes": corpus.ENDINGS,
        "results_that_it_changes_to_the_same": {
            level: sum(len(found["levels"][level][it]["raw"]["different"])
                       - len(found["levels"][level][it]["normalized"]["different"]) for it in corpus.PROTOCOLS)
            for level in levels}}
    found["fallbacks"] = {level: fallbacks(level, corpus.load(results / f"build-{level}.json")) for level in levels}
    return found


def compare(args):
    found = summary(args.results, args.levels)
    path = args.results / "summary.json"
    path.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    for level, protocols in found["levels"].items():
        for protocol, it in protocols.items():
            print(f"{level} {protocol}: {it['raw']['same']} of {it['raw']['of']} the same raw, "
                  f"{it['normalized']['same']} normalized, {len(it['not_built'])} not built, "
                  f"{len(it['different_between_runs'])} differ between runs")
            for case, wrong in it["raw"]["different"].items():
                print(f"  {case}: {', '.join(wrong)}")
    print("fallbacks:", json.dumps(found["fallbacks"], indent=1))


def record(args):
    """A level as `corpus.py run` writes it, with every output in full."""
    raw = corpus.load(args.results / f"raw-{args.level}.json")
    cases = {it["label"]: it for it in corpus.load(corpus.MANIFEST)["cases"]}
    for row in raw["programs"]:
        if "missing" not in row:
            row |= {it: [unpacked(result, cases[row["label"]]["expect"][it]) for result in row[it]]
                    for it in corpus.PROTOCOLS}
    corpus.write_json(args.file, raw, rows=("programs",))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)

    def add(name, function, *paths):
        made = commands.add_parser(name)
        made.set_defaults(function=function)
        for path in paths:
            made.add_argument(path, type=Path)
        return made

    def levels(made):
        made.add_argument("--levels", type=lambda text: text.split(","), default=COMPARED,
                          help="of baseline, quick and o3 (default: baseline,o3)")

    for made in (add("build", build, "compiler", "out"), add("run", run, "out")):
        levels(made)
        made.add_argument("--jobs", type=int, default=2, help="how many programs at once (default: 2)")
        made.add_argument("--only", help="a regular expression that the cases' ids have to match")
        made.add_argument("--disk", type=float, default=25, help="stop below this many free GB (default: 25)")
    made.add_argument("--runs", type=int, default=5, help="runs of each program each way (default: 5)")
    levels(add("collect", collect, "out", "results"))
    made = add("compare", compare)
    made.add_argument("results", type=Path, nargs="?", default=RESULTS)
    levels(made)
    made = commands.add_parser("record")
    made.set_defaults(function=record)
    made.add_argument("level", choices=LEVELS)
    made.add_argument("file", type=Path)
    made.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args()
    if not set(getattr(args, "levels", ())) <= set(LEVELS):
        parser.error(f"the levels are {', '.join(LEVELS)}")
    args.function(args)


if __name__ == "__main__":
    main()
