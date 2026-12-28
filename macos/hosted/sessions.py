#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare each build of an edit session with a clean build, on Apple Silicon or ARM64 Linux."""
import argparse
import collections
import contextlib
import json
import os
from pathlib import Path
import platform
import selectors
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

MAC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MAC / "llvm"), str(MAC / "optimizer"), str(MAC / "bootstrap"), str(MAC)]
import run as llvm
import build as cached
import compare
import cross
import live
import mir_replay
import validate

EXAMPLE = Path(__file__).resolve().parent / "sessions-example"
EXPECTED = EXAMPLE / "expected.json"
CRATES = {"shapes": ("shapes/lib.rt", ("std",)), "rules": ("rules/lib.rt", ("std", "shapes")),
          "app": ("app/main.rt", ("std", "shapes", "rules"))}
SEEDS = llvm.DEFAULTS
# Each edit of the dependency replaces one text in what the edit before it left. After the revert, the
# file is the original again.
EDITS = {
    "body": ("rotate_left(5)", "rotate_left(6)"),
    "generic": ("wrapping_mul(3)", "wrapping_mul(5)"),
    "literal": ("AWARD: u32 = 10", "AWARD: u32 = 20"),
    "text": ('"win"', '"a longer label"'),
    "layout": ("    pub tag: u8,\n    pub score: u32,\n", "    pub score: u32,\n    pub tag: u64,\n"),
    "revert": None,
    "invalid": ("AWARD: u32 = 10", "AWARD: u32 = true"),
    "repair": ("AWARD: u32 = true", "AWARD: u32 = 30"),
}
STATES = ("original", *EDITS)
LEVELS = {"quick": (), "baseline": ("--baseline",)}
MODES = ("incremental", "watch")
LIMIT = 900


def require(condition, message):
    if not condition:
        raise ValueError(message)


def versions():
    """The dependency's source in each state."""
    original = (EXAMPLE / "shapes.rs").read_text()
    texts = {"original": original}
    text = original
    for name, edit in EDITS.items():
        if edit is None:
            text = original
        else:
            require(text.count(edit[0]) == 1, f"the {name} edit doesn't match the dependency once")
            text = text.replace(*edit)
        texts[name] = text
    return texts


def reference(work):
    """What rustc's program answers in each state, or None if rustc refuses the source."""
    answers = {}
    for state, text in versions().items():
        folder = work / state
        folder.mkdir()
        (folder / "shapes.rs").write_text(text)
        command = ["rustc", "--edition=2024", "-Copt-level=3", "-Coverflow-checks=yes", "-Cpanic=abort",
                   "-L", folder, "--out-dir", folder]
        built = subprocess.run([*command, "--crate-type=rlib", folder / "shapes.rs"], capture_output=True, text=True)
        if built.returncode:
            require("mismatched types" in built.stderr, f"rustc refused {state}: {built.stderr[:2048]}")
            answers[state] = None
            continue
        llvm.command("rustc rules", [*command, "--crate-type=rlib", "--extern", "shapes", EXAMPLE / "rules.rs"])
        llvm.command("rustc app", [*command, "--extern", "shapes", "--extern", "rules", EXAMPLE / "app.rs"])
        answers[state] = {"lines": observe(folder / "app"), "step": step(folder / "app", 5)}
    return answers


def observe(program):
    result = compare.run(program.name, [program], "".join(f"{it}\n" for it in SEEDS).encode(), 60)
    require(not result.status and not result.stderr, f"{program} failed: {result!r}")
    return result.stdout.decode("ascii").splitlines()


def step(program, state):
    result = compare.run(program.name, [program, "step"], f"{state}\n".encode(), 60)
    require(not result.status and not result.stderr, f"{program} failed: {result!r}")
    return int(result.stdout)


class Project:
    """The three crates. An edit replaces a file by a rename, so a watcher never sees half of it."""

    def __init__(self, folder):
        self.folder, self.texts = folder, versions()
        for name, (path, _) in CRATES.items():
            (folder / path).parent.mkdir(parents=True)
            self.write(path, (EXAMPLE / (name + ".rs")).read_text())
        self.manifest = folder / "app.crates"
        self.manifest.write_text("".join(f"{name} {path} {' '.join(deps)}\n"
                                         for name, (path, deps) in CRATES.items()))

    def write(self, path, text):
        # A root that ends in .rt has to name its dialect, which rustc wouldn't know.
        new = self.folder.with_name("saved")
        new.write_text("#![dialect(Rust)]\n" + text)
        os.replace(new, self.folder / path)

    def edit(self, state):
        self.write(CRATES["shapes"][0], self.texts[state])


class Lines:
    """Reads a process's lines, and gives up on one that doesn't come."""

    def __init__(self, stream):
        self.stream, self.rest = stream, b""

    def next(self, limit=LIMIT):
        deadline = time.monotonic() + limit
        with selectors.DefaultSelector() as events:
            events.register(self.stream, selectors.EVENT_READ)
            while b"\n" not in self.rest:
                require(events.select(max(0, deadline - time.monotonic())), "no answer in time")
                chunk = os.read(self.stream.fileno(), 65536)
                require(chunk, f"it ended before it answered, after {self.rest!r}")
                self.rest += chunk
        line, _, self.rest = self.rest.partition(b"\n")
        return line.decode()


class Running:
    """A program that was started and is still there."""

    def __init__(self, program, state):
        self.state = state
        self.process = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.lines = Lines(self.process.stdout)

    def answers(self):
        require(self.process.poll() is None, f"the app of `{self.state}` is gone")
        seen = []
        for seed in SEEDS:
            self.process.stdin.write(f"{seed}\n".encode())
            seen.append(self.lines.next(60))
        return seen

    def image(self):
        """On Linux, the digest of the file that it runs, even if that has no name any more."""
        path = Path(f"/proc/{self.process.pid}/exe")
        return llvm.digest(path) if platform.system() == "Linux" else None

    def stop(self):
        self.process.stdin.close()
        try:
            require(self.process.wait(60) == 0, f"the app of `{self.state}` failed at its end")
        finally:
            self.process.kill()
            self.process.wait()
            self.process.stdout.close()


class Builder:
    """Clean builds, and how to run what any build made."""

    def __init__(self, compiler, library, work, threads):
        self.compiler, self.work, self.threads = compiler, work, threads
        self.is_mac = platform.system() == "Darwin"
        roots = {name: (library / name / "src/lib.rt", deps) for name, deps in cross.LIBRARY.items()}
        roots |= {name: (work / "sources" / path, ("core", *deps)) for name, (path, deps) in CRATES.items()}
        for root, _ in roots.values():
            require(root.is_file() and "," not in str(root), f"missing or unusable {root}")
        self.crates = [f"{name}=" + ",".join([str(root), *deps]) for name, (root, deps) in roots.items()]
        self.made, self.sorted = {}, []
        if self.is_mac:
            with contextlib.chdir(work):
                self.writer = mir_replay.translator(Path("."))

    def command(self, output, *options):
        return [self.compiler, "build", "--unproved", "--crate-name", "app", "--library-crates",
                ",".join(cross.LIBRARY), "--threads", str(self.threads), "--output", output, *options, *self.crates]

    def clean(self, level, state):
        """A new process builds all ten crates from source into a new folder. Both kinds of session compare
        with the same one, as the sources are at the same paths."""
        if (level, state) not in self.made:
            folder = self.work / f"clean-{level}-{state}"
            folder.mkdir()
            result = subprocess.run(self.command(folder / "app", *LEVELS[level]), cwd=self.work, text=True,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=LIMIT)
            require(result.returncode in (0, 1) and not result.stdout, f"the clean build of {state}: {result!r}")
            require([it.name for it in folder.iterdir()] == ["app"] * (result.returncode == 0),
                    f"the clean build of {state} left {list(folder.iterdir())}")
            program = None if result.returncode else self.runnable(folder / "app", f"clean-{level}-{state}-app")
            self.made[level, state] = result, folder / "app", program
        return self.made[level, state]

    def first(self, level, state):
        """The first program of a new session, which nothing has patched yet."""
        output = self.work / f"first-{level}-{state}"
        if not output.exists():
            result = subprocess.run(self.command(output, "--incremental", *LEVELS[level]), cwd=self.work, text=True,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=LIMIT)
            require((result.returncode, result.stdout) == (0, "ok\n"), f"a new session at {state}: {result!r}")
        return output

    def runnable(self, elf, name):
        """The program itself on Linux, and a signed Mac program with the same code on a Mac."""
        if not self.is_mac:
            return elf
        image, program = self.work / (name + ".s"), self.work / name
        translate = [self.work / "translator", elf, image]
        result = subprocess.run(translate, capture_output=True, text=True, timeout=300)
        if result.returncode and "invalid executable function" in result.stderr:
            self.sorted.append(name)
            translate[1] = self.work / (name + ".sorted")
            translate[1].write_bytes(in_order(elf.read_bytes()))
            result = subprocess.run(translate, capture_output=True, text=True, timeout=300)
            translate[1].unlink()
        require(not result.returncode, f"the Mac writer refused {name}: {result.stderr[:2048]}")
        cross.check_image(image)
        subprocess.run(["/bin/sh", cross.LINK, image, program], cwd=self.work, check=True,
                       stdin=subprocess.DEVNULL, timeout=600)
        image.unlink()
        counts = collections.Counter(label for label, _, _ in validate.symbols(elf))
        validate.check(elf, program, [it for it, count in counts.items()
                                      if count == 1 and it.partition("::")[0] in CRATES])
        return program


def in_order(data):
    """The same file with its function symbols sorted, and no symbol for the session's spare code.

    A session moves a function that has outgrown its place into that spare room, and its symbol with it.
    The Mac writer wants functions in order, with nothing in two of them. No byte that is loaded changes."""
    table, = struct.unpack_from("<Q", data, 40)
    count, = struct.unpack_from("<H", data, 60)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, table + 64 * at) for at in range(count)]
    (_, _, _, _, start, size, strings, _, _, step), = (it for it in sections if it[1] == 2)
    require(step == 24 and not size % step, "unexpected symbol table")
    entries, functions_ = [], []
    for at in range(start, start + size, step):
        entry = data[at:at + step]
        name, info, _, _, address, _ = struct.unpack("<IBBHQQ", entry)
        if info & 15 != 2:
            entries.append(entry)
        elif data[sections[strings][4] + name:].startswith(b"_spare\0"):
            entries.append(entry[:4] + bytes([info & ~15]) + entry[5:])
        else:
            functions_.append((address, entry))
    ordered = b"".join([*entries, *(entry for _, entry in sorted(functions_))])
    return data[:start] + ordered + data[start + size:]


def functions(elf):
    """Each function's instructions, by name. An address in one becomes the function that it leads to, or a
    mark if it leads elsewhere, since a session's program has its parts at other places."""
    data = elf.read_bytes()
    found = [it for it in validate._functions(data) if it[0] != "_spare"]
    starts = {va: name for name, va, _, _ in found}
    lead = found[0][3] - found[0][1]

    def leads(target):
        """A function that a session has moved leaves a jump at its old place."""
        if target not in starts and 0 <= target + lead <= len(data) - 4:
            word, = struct.unpack_from("<I", data, target + lead)
            if word >> 26 == 5:
                target += signed(word) * 4
        return starts.get(target, "elsewhere")

    code = collections.defaultdict(list)
    for name, va, size, at in found:
        words, pages = [], set()
        for offset in range(0, size - size % 4, 4):
            word, = struct.unpack_from("<I", data, at + offset)
            words.append(symbolic(word, va + offset, va, size, leads, pages))
        code[name].append(tuple(words))
    return {name: sorted(copies, key=repr) for name, copies in code.items()}


def signed(word):
    """The 26 bits of a branch."""
    return (word & 0x3ffffff ^ 0x2000000) - 0x2000000


def symbolic(word, here, start, size, leads, pages):
    """`pages` holds the registers that an `adrp` has set, whose low bits the next instructions add."""
    base = word >> 5 & 31
    if word & 0x7c000000 == 0x14000000:  # b, bl
        target = here + signed(word) * 4
        if not start <= target < start + size:
            return word & 0xfc000000, leads(target)
    elif word & 0x1f000000 == 0x10000000:  # adr, adrp
        pages.add(word & 31)
        return word & 0x9f00001f, "address"
    elif base in pages and (word & 0xffc00000 == 0x91000000 or word & 0x3b000000 == 0x39000000):
        # add, and the loads and stores that take an offset
        return word & ~0x3ffc00, "address"
    return word


def compare_code(session, clean):
    """How the clean build's functions differ from the session's. A generic one can have several copies. The
    session's program also has those that nothing reaches, so only their number is of interest."""
    ours, theirs = functions(session), functions(clean)
    different = sorted(name for name, code in theirs.items() if name in ours and set(code) - set(ours[name]))
    absent = sorted(theirs.keys() - ours.keys())
    return {"same": len(theirs) - len(different) - len(absent), "different": different, "only_clean": absent,
            "only_session": len(ours.keys() - theirs.keys())}


def verify(report):
    """Whether the edits left the code that they should. A session leaves each crate replaceable, so its Quick
    code differs from a clean build's from the start. Its baseline code does so only where a program starts."""
    for name, states in report["sessions"].items():
        for state, about in states.items():
            for other, code in about.get("functions", {}).items():
                is_own = other == "clean build"
                known = {"_start"} if is_own and name.endswith("baseline") else set()
                require(not code["only_clean"], f"{state} in {name} lacks {code['only_clean'][:9]} of a {other}")
                if not is_own or known:
                    require(set(code["different"]) <= known, f"{state} in {name} has other code than a {other}: "
                            f"{len(code['different'])} functions, such as {code['different'][:9]}")


class Session:
    """One `rattle build` that stays, and builds again on request or by itself."""

    def __init__(self, builder, level, mode):
        self.folder = builder.work / f"{mode}-{level}"
        self.folder.mkdir()
        self.output, self.mode, self.read = self.folder / "app", mode, 0
        self.said = builder.work / f"{mode}-{level}.errors"
        with self.said.open("wb") as errors:
            self.process = subprocess.Popen(builder.command(self.output, f"--{mode}", *LEVELS[level]),
                                            cwd=builder.work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=errors, bufsize=0)
        self.lines = Lines(self.process.stdout)

    def ask(self):
        if self.mode == "incremental":
            self.process.stdin.write(b"\n")

    def answer(self):
        """Its verdict, and what it said since the last one."""
        verdict = self.lines.next()
        text = self.said.read_text()
        new, self.read = text[self.read:], len(text)
        return verdict, new

    def end(self):
        """An incremental session ends with its input. A watching one has to be stopped."""
        if self.mode == "incremental":
            self.process.stdin.close()
            return self.process.wait(60)
        self.stop()
        return None

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(60)
        self.process.stdin.close()
        self.process.stdout.close()


def session(builder, project, expected, level, mode):
    """Takes one session through every state. Returns what it saw in each."""
    project.edit("original")
    running, seen, inode = None, {}, None
    it = Session(builder, level, mode)
    try:
        for state in STATES:
            where = f"{state} in {mode} {level}"
            if state != "original":
                project.edit(state)
                it.ask()
            verdict, said = it.answer()
            clean, clean_elf, clean_program = builder.clean(level, state)
            require(said == clean.stderr, f"{where} said {said!r}, and a clean build {clean.stderr!r}")
            if expected[state] is None:
                seen[state] = failed(it, where, verdict, said, clean, running, expected)
                require(running.image() in (None, seen[running.state]["sha256"]), f"{where} replaced the running file")
                continue
            require((verdict, clean.returncode) == ("ok", 0), f"{where} gave {verdict}: {said}")
            elf = builder.work / f"{mode}-{level}-{state}.elf"
            shutil.copy(it.output, elf)
            program = builder.runnable(it.output, f"{mode}-{level}-{state}")
            require(observe(program) == observe(clean_program) == expected[state]["lines"],
                    f"{where} answers {observe(program)}, and a clean build {observe(clean_program)}")
            now = it.output.stat().st_ino
            about = {"answer": verdict, "sha256": llvm.digest(elf), "clean_sha256": llvm.digest(clean_elf),
                     "same_file_as_before": now == inode, "functions": {
                         "clean build": compare_code(elf, clean_elf),
                         "new session": compare_code(elf, builder.first(level, state))}}
            inode = now
            if running:
                # The app of the last good build answered through the failure, and does after the repair too.
                require(running.answers() == expected[running.state]["lines"], f"{where} changed the running app")
                about["still_running"] = running.state
                running.stop()
                running = None
            if state == "revert":
                running = Running(program, state)
                require(running.answers() == expected[state]["lines"], f"the app of {where} answers otherwise")
            seen[state] = about
            print("PASS", where, flush=True)
        seen["end"] = ended(it, project, builder, level)
    finally:
        if running:
            running.process.kill()
            running.process.wait()
        it.stop()
    return seen


def failed(it, where, verdict, said, clean, running, expected):
    """The build left no program that could pass for its own, and the last good one still runs."""
    require((verdict, clean.returncode) == ("failed", 1) and "error" in said, f"{where} gave {verdict}: {said}")
    require(not os.path.lexists(it.output), f"{where} failed and left a program")
    require(running.answers() == expected[running.state]["lines"], f"{where} changed the running app")
    about = {"answer": verdict, "said": said.replace(f"{it.folder.parent}/", ""), "still_running": running.state,
             "left": sorted(path.name for path in it.folder.iterdir())}
    print("PASS", where, "is refused, and the app of", running.state, "still runs", flush=True)
    return about


def ended(it, project, builder, level):
    """An incremental session that ends on a failed build says so and leaves nothing."""
    if it.mode == "incremental":
        project.edit("invalid")
        it.ask()
        verdict, said = it.answer()
        require((verdict, said) == ("failed", builder.clean(level, "invalid")[0].stderr), f"it ended with {verdict}")
    status = it.end()
    left = sorted(path.name for path in it.folder.iterdir())
    require((status, left) == ((1, []) if it.mode == "incremental" else (None, ["app"])),
            f"the {it.mode} session ended with {status} and left {left}")
    return {"status": status, "left": left}


def bootstrap(compiler, library, prefix):
    """What `build.py` needs: this compiler, and each library crate as the baseline generator compiles it."""
    lib = prefix / "lib"
    lib.mkdir(parents=True)
    (prefix / "bin").mkdir()
    shutil.copy(compiler, prefix / "bin/rattle-bootstrap")
    for name, deps in cross.LIBRARY.items():
        inputs = [arg for dep in deps for arg in ("--interface", lib / f"{dep}.interface",
                                                  "--codegen-interface", lib / f"{dep}.codegen-interface")]
        for kind in cached.KINDS:
            cached.run(compiler, kind, "--library-crates", cached.LIBS, "--crate-name", name,
                       "--output", lib / f"{name}.{kind}", *(["--baseline"] if kind == "object" else []),
                       *inputs, library / name / "src/lib.rt")
    return prefix


def watcher(prefix, project, work, expected):
    """The same states through `live.py watch`, which keeps finished crates and the last good program."""
    database, seen = work / "state.sqlite", {}
    command = [sys.executable, "-B", MAC / "live.py", "--db", database, "--timeout", "120"]
    project.edit("original")

    def ask(*words):
        result = subprocess.run([*command, *words], cwd=work, capture_output=True, text=True, timeout=300)
        require(not result.returncode, f"live.py {words}: {result.stdout}{result.stderr}")
        return json.loads(result.stdout)

    def clean(state):
        output = work / f"clean-{state}"
        cached.build(prefix, project.manifest, output)
        return output

    watching = [*command, "watch", "--native", prefix, "--cache", work / "cache", "--interval", "0.1",
                "--build-timeout", str(LIMIT), project.manifest]
    with (work / "watcher.errors").open("wb") as errors, \
            subprocess.Popen(watching, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=errors, bufsize=0) as process:
        lines, last = Lines(process.stdout), None
        try:
            for state in STATES:
                if state != "original":
                    project.edit(state)
                event = json.loads(lines.next())
                require(event["event"] == "building", f"unexpected {event}")
                event = json.loads(lines.next())
                source = live.fingerprint(project.manifest)
                ok = expected[state] is not None
                require(event["event"] == ("activated" if ok else "rejected"), f"{state} gave {event}")
                now = ask("status")
                if ok:
                    require(event["source"] == now["source"] == source, f"{state} activated another source")
                    with contextlib.closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
                        code, = db.execute("SELECT program FROM versions WHERE id=?", (now["version"],)).fetchone()
                    require(code == clean(state).read_bytes(), f"{state} differs from its clean build")
                    seen[state] = {"event": "activated", "version": now["version"],
                                   "same_bytes_as_clean": True, "sha256": llvm.digest(work / f"clean-{state}")}
                    last = state
                else:
                    try:
                        clean(state)
                    except subprocess.CalledProcessError:
                        require(not (work / f"clean-{state}").exists(), f"the clean build of {state} left a program")
                    else:
                        raise ValueError(f"the clean build of {state} passed")
                    require(now["version"] == seen[last]["version"] and now["source"] != source,
                            f"{state} replaced the program of {last}")
                    seen[state] = {"event": "rejected", "version": now["version"], "still_active": last}
                # What an action does shows which program is active. It takes the state that the last one left.
                before = ask("status", "--show-state")["state"]
                ask("send", "step")
                after = ask("status", "--show-state")["state"]
                require(after == step(work / f"clean-{last}", before), f"after {state}, an action isn't {last}'s")
                print("PASS", state, "in live.py watch,", seen[state]["event"], flush=True)
        finally:
            process.terminate()
    return seen


def check(compiler, library, prefix, work, threads):
    host = platform.system(), platform.machine()
    require(host in (("Darwin", "arm64"), ("Linux", "aarch64")), "use Apple Silicon or ARM64 Linux")
    expected = json.loads(EXPECTED.read_text())
    require(tuple(expected) == STATES and expected["original"] == expected["revert"], "unexpected answers")
    project = Project(work / "sources")
    builder = Builder(compiler, library, work, threads)
    report = {"scope": "unproved builds of one three-crate program, compared on a finite set of inputs",
              "proved": False, "system": " ".join((*host, platform.mac_ver()[0] or platform.release())),
              "compiler_sha256": llvm.digest(compiler), "sessions": {}}
    for level in LEVELS:
        for mode in MODES:
            report["sessions"][f"{mode}-{level}"] = session(builder, project, expected, level, mode)
    if builder.is_mac:
        report["mac_writer"] = {"source_sha256": builder.writer, "needed_sorted_symbols": builder.sorted}
    folder = work / "live"
    folder.mkdir()
    prefix = prefix or bootstrap(compiler, library, work / "prefix")
    report["live"] = watcher(prefix, project, folder, expected)
    report["live_compiler_sha256"] = llvm.digest(prefix / "bin/rattle-bootstrap")
    require(report["compiler_sha256"] == llvm.digest(compiler), "the compiler changed during the check")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted full rattle executable for this machine")
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library",
                        help="matching Rattle source library, default rattle/library")
    parser.add_argument("--prefix", type=Path, 
                        help="bootstrap prefix for live.py's watcher, by default one made with the compiler")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("-o", "--output", type=Path, required=True, help="new report")
    args = parser.parse_args()
    try:
        require(not os.path.lexists(args.output), "choose a new report")
        with tempfile.TemporaryDirectory(prefix="rattle-sessions-") as work:
            report = check(args.compiler.resolve(strict=True), args.library.resolve(strict=True),
                           args.prefix and args.prefix.resolve(strict=True), Path(work).resolve(), args.threads)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        verify(report)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"sessions: {error}\n")
    print("PASS", args.output)


if __name__ == "__main__":
    main()
