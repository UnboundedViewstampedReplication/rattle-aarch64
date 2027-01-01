#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Find the stage at which each toy fault is caught, in Rattle and in Rust, on Apple Silicon."""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from unittest import mock

HERE = Path(__file__).resolve().parent
KINDS = {"arithmetic": ("add", "divide", "shift", "narrow", "constant"), "indexing": ("index", "range", "literal"),
         "missing value": ("unwrap", "arm"), "lifetime": ("scope", "moved", "changed", "dangling")}
CASES = [name for names in KINDS.values() for name in names]
# What the repaired versions return, with every tool.
RIGHT = dict.fromkeys(CASES, 255) | {"constant": 250, "literal": 3, "scope": 7, "moved": 7, "changed": 1, "dangling": 7}

# The same file is a module of plain Rattle as `case.rt`, and of the Rust dialect as `case.rs`.
DIALECTS = {"plain": "case.rt", "dialect": "case.rs"}
# A crate promises that it is safe, or also that it never panics.
PROMISES = {"safe": "", "never panics": "#![never_panics]\n"}
RATTLE_MAIN = "mod case;\n\nfn main() -> u8 {\n    case::run()\n}\n"
RUST_MAIN = "mod case;\n\nfn main() {\n    std::process::exit(case::run().into())\n}\n"
LEVELS = {"quick": (), "o3": ("-O3",), "baseline": ("--baseline",)}
RUST = {"rust debug": "0", "rust release": "3"}
COLUMNS = [*((d, p) for d in DIALECTS for p in PROMISES), *RUST]

# Where the faulty version of each case is caught, in the order of COLUMNS: C at compile time, P by the
# proof, R by a check at run time, and - for nowhere.
CAUGHT = {
    "add": "PPRPR-",
    "divide": "PPRPRR",
    "shift": "PPRPR-",
    "narrow": "PP----",
    "constant": "CCCCCC",
    "index": "PPRPRR",
    "range": "PPRPRR",
    "literal": "PPRPCC",
    "unwrap": "RPRPRR",
    "arm": "CCCCCC",
    "scope": "CCCCCC",
    "moved": "CCCCCC",
    "changed": "CCCCCC",
    "dangling": "PPPP--",
}
# Why: what Rattle says at compile time or at run time, what rustc or its program says, and the goal
# that stays open in plain Rattle and in the dialect.
OVERFLOW, SHIFT, ZERO = "attempt to add with overflow", "attempt to shift left with overflow", "attempt to divide by zero"
NONE = "called `Option::unwrap()` on a `None` value"
WHY = {
    "add": (OVERFLOW, OVERFLOW, "overflow_add-result", "add-allowed"),
    "divide": (ZERO, ZERO, "nonzero_div-result", "div-allowed"),
    "shift": (SHIFT, SHIFT, "overflow_shl-result", "shl-allowed"),
    "narrow": ("", "", "cast-result", ""),
    "constant": ("computing this constant faulted: Overflow", "E0080", "", ""),
    "index": ("index out of bounds", "index out of bounds", "in_bounds-items", "check_bound-allowed"),
    "range": ("range out of bounds", "range end index 4 out of range", "index-requires", "checked_subslice-allowed"),
    "literal": ("index out of bounds", "operation will panic at runtime", "in_bounds-items", "check_bound-allowed"),
    "unwrap": (NONE, NONE, "unwrap-allowed", "unwrap-allowed"),
    "arm": ("this `match` doesn't cover `Option::None`", "E0004", "", ""),
    "scope": ("a borrowed value doesn't live long enough", "E0597", "", ""),
    "moved": ("this value may have been moved", "E0382", "", ""),
    "changed": ("this is assigned while it is borrowed", "E0506", "", ""),
    "dangling": ("", "", "loading", "loading"),
}
# Two steps of the proof by hand for `dangling`. In the faulty version the byte's storage ends first.
LOADING = '          loading _ _ "byte" refl itself\n'
RELEASING = '          releasing "byte" "storage" refl (mono (points_room _ _ _) itself)\n'
RAW = "no rule proves this statement: this makes or follows a raw pointer"
GOAL = re.compile(r"(?m)^ *goal (\S+?)(?:, line \d+)? : (.+)$")


def require(holds, message):
    if not holds:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def first_error(text):
    """The first error in a compiler's report, on one line."""
    lines = [line.strip() for line in text.splitlines() if re.match(r"\s*error\b", line)]
    return lines[0] if lines else ""


def goals(text):
    """The open goals that a refused proof names, each with its proposition."""
    return GOAL.findall(text)


def by_hand(text, path):
    """The step of a proof by hand that an error points at."""
    at = re.search(re.escape(str(path)) + r":(\d+):", text)
    step = path.read_text(encoding="utf-8").splitlines()[int(at[1]) - 1].split() if at else []
    return [(step[0], " ".join(step))] if step else []


def ending(how, errors):
    """How a program ended, with the first line that it printed on the way out."""
    said = [line for line in errors.splitlines() if line and not line.startswith("thread '")]
    return how + (f": {said[0]}" if said else "")


def answers(name, version):
    """The proofs of a case. For most, that is the default tactic."""
    path = HERE / f"proofs/{name}.antt"
    text = (path if path.exists() else HERE / "proofs/default.antt").read_text(encoding="utf-8")
    if name == "dangling":
        require(text.count(LOADING + RELEASING) == 1, "the proof by hand has other steps")
        if version == "faulty":
            text = text.replace(LOADING + RELEASING, RELEASING + LOADING)
    return text


def check_driver(build, proof):
    """Some review kits carry the release number but an older proof driver."""
    missing = []
    try:
        inspect.signature(proof.verify).bind(None, None, None, None, projects={})
    except (AttributeError, TypeError, ValueError):
        missing.append("proof.verify accepting projects=")
    emitter = getattr(build, "EMITTER", None)
    if not emitter or not Path(emitter).is_file() or not os.access(emitter, os.X_OK):
        missing.append("an executable build.EMITTER")
    if missing:
        raise SystemExit(f"Incompatible Rattle kit, missing {' and '.join(missing)}. "
                         "Use the published parasxos/tap/rattle-arm64 0.3.2 kit.")


class Checker:
    def __init__(self, prefix, work):
        self.prefix, self.work = prefix, work
        self.share = prefix / "share/rattle"
        # The installation is only read, so Python must not cache the driver in it.
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(self.share / "host"))
        os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0")
        import build
        import proof
        check_driver(build, proof)
        self.driver, self.proof, self.compiler = build, proof, prefix / "bin/rattle-host"
        self.core = self.share / "library/core/src/lib.rt"
        self.watcher = work / "watch"
        subprocess.run(["/usr/bin/clang", "-O2", "-Wall", "-Werror", HERE / "watch.c", "-o", self.watcher], check=True)

    def call(self, command, log, cwd=None, **options):
        result = subprocess.run(command, cwd=cwd, stdin=options.pop("stdin", subprocess.DEVNULL),
                                capture_output=True, text=True, **options)
        log.write_text(result.stderr, encoding="utf-8")
        require(result.returncode in (0, 1), f"{log.stem} ended with {result.returncode}\n{result.stderr[-2048:]}")
        return result

    def run(self, program):
        result = subprocess.run([self.watcher, program], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        require(result.returncode == 0 and re.fullmatch(r"(exit|signal) \d+\n", result.stdout), f"{program}: {result}")
        return ending(result.stdout.strip(), result.stderr)

    def crate(self, name, version, dialect, promise, kind=""):
        folder = self.work / name / version / f"{dialect}-{kind or promise}".replace(" ", "-")
        folder.mkdir(parents=True)
        (folder / DIALECTS[dialect]).write_bytes((HERE / version / f"{name}.rs").read_bytes())
        (folder / "main.rt").write_text(PROMISES[promise] + RATTLE_MAIN, encoding="utf-8")
        (folder / "Lib.antt").write_text(answers(name, version), encoding="utf-8")
        return folder

    def link(self, image, program):
        self.driver.cross.check_image(image)
        subprocess.run(["/bin/sh", self.driver.cross.LINK, image, program], check=True, stdin=subprocess.DEVNULL,
                       capture_output=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True)

    def compiled(self, folder):
        """What each generator makes of a crate, with no proof."""
        found = {}
        for level, flags in LEVELS.items():
            image = folder / f"{level}.s"
            result = self.call([self.compiler, "build", "--unproved", "--threads", "2", "--target", "aarch64-macos",
                                *flags, "--library-crates", "core", "--crate-name", "app", "--output", image,
                                f"core={self.core}", f"app={folder / 'main.rt'},core"], folder / f"{level}.log")
            if result.returncode:
                require(first_error(result.stderr), f"no reason for a refusal in {folder}")
                found[level] = {"refused": first_error(result.stderr)}
            else:
                self.link(image, folder / level)
                found[level] = {"ran": self.run(folder / level)}
        return found

    def prove_library(self, folder):
        """The installed driver proves the library and one program. Keep its last two commands."""
        base = self.work / "library"
        base.mkdir()
        crates = [("core", self.core, ()), ("app", folder / "main.rt", ("core",))]
        projects = {"app": ({}, {"Lib.antt": folder / "Lib.antt"})}
        with mock.patch.object(self.proof.subprocess, "run", wraps=subprocess.run) as calls:
            self.proof.verify(self.compiler, self.share, crates, base, projects=projects)
        commands = [[str(word) for word in it.args[0]] for it in calls.call_args_list]
        require([it[1] for it in commands[-2:]] == ["theorem", "verdict"], "the driver has other steps")
        self.base, self.first, self.commands = base, str(folder), commands[-2:]

    def proved(self, folder):
        """The driver's own two commands for another program: its theorem, and the verdict that links it."""
        names = {"app.theorem": str(folder / "app.theorem"), "program.mir": str(folder / "program.mir")}
        for command in self.commands:
            step = command[1]
            words = [names.get(word, word.replace(self.first, str(folder))) for word in command]
            result = self.call(words, folder / f"{step}.log", cwd=self.base)
            if result.returncode:
                require(not (folder / "program.mir").exists(), f"a refused program was written in {folder}")
                return {"refused at": step, "reason": first_error(result.stderr),
                        "goals": goals(result.stderr) or by_hand(result.stderr, folder / "Lib.antt")}
        with (folder / "program.mir").open("rb") as mir, (folder / "image.s").open("xb") as image:
            subprocess.run([self.driver.EMITTER], stdin=mir, stdout=image, check=True)
        self.link(folder / "image.s", folder / "proved")
        return {"ran": self.run(folder / "proved")}

    def unanswered(self, name, version, dialect):
        """The same program with only the default tactic."""
        folder = self.crate(name, version, dialect, "safe", "default")
        (folder / "Lib.antt").write_bytes((HERE / "proofs/default.antt").read_bytes())
        return self.proved(folder)


def rust(folder, name, version):
    """What rustc makes of a case, in a debug and a release build."""
    folder.mkdir(parents=True)
    (folder / "case.rs").write_bytes((HERE / version / f"{name}.rs").read_bytes())
    (folder / "main.rs").write_text(RUST_MAIN, encoding="utf-8")
    found = {}
    for build, level in RUST.items():
        program = folder / f"o{level}"
        made = subprocess.run(["rustc", "--edition", "2024", "-C", f"opt-level={level}", "main.rs", "-o", program],
                              cwd=folder, capture_output=True, text=True)
        if made.returncode:
            found[build] = {"refused": first_error(made.stderr)}
            continue
        result = subprocess.run([program], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        found[build] = {"ran": ending(f"exit {result.returncode}", result.stderr)}
    return found


def caught(entry, column):
    """The stage that first stops this version of a case in a column, and its reason."""
    if column in RUST:
        found = entry[column]
        refused = found.get("refused")
    else:
        dialect, promise = column
        made = entry[dialect]["unproved"]
        reasons = {it.get("refused") for it in made.values()}
        require(len(reasons) == 1, f"the generators don't agree on what compiles: {made}")
        refused = reasons.pop()
        found = {} if refused else entry[dialect]["proofs"][promise]
    if refused:
        return "C", refused
    if "refused at" in found:
        return "P", " ".join(goal for goal, _ in found["goals"])
    how, _, said = found["ran"].partition(": ")
    # Rust's panics exit with 101, and Rattle's die of SIGILL. No program here returns 101.
    return ("R", said) if how in ("exit 101", "signal 4") else ("-", "")


def check(checker, names, record):
    crates = {}
    for name in names:
        for version in ("repaired", "faulty"):
            entry = record.setdefault(name, {})[version] = rust(checker.work / name / version / "rust", name, version)
            for dialect in DIALECTS:
                folders = {promise: checker.crate(name, version, dialect, promise) for promise in PROMISES}
                entry[dialect] = {"unproved": checker.compiled(folders["safe"]), "proofs": {}}
                crates[name, version, dialect] = folders
            print(f"compiled {version} {name}", flush=True)
    checker.prove_library(crates[names[0], "repaired", "plain"]["safe"])
    print("proved the library", flush=True)
    for (name, version, dialect), folders in crates.items():
        found = record[name][version][dialect]
        if "refused" in found["unproved"]["quick"]:
            continue
        for promise, folder in folders.items():
            found["proofs"][promise] = checker.proved(folder)
        if name == "dangling":
            found["unanswered"] = checker.unanswered(name, version, dialect)
        print(f"proof of {version} {name}, {dialect}: {found['proofs']}", flush=True)


def judge(record):
    """Everything that differs from what the tables above say."""
    wrong = []
    for name, entry in record.items():
        faulty, repaired = entry["faulty"], entry["repaired"]
        want = {"ran": f"exit {RIGHT[name]}"}
        runs = [("rust", column, repaired[column]) for column in RUST]
        for dialect in DIALECTS:
            runs.extend((dialect, *it) for it in repaired[dialect]["unproved"].items())
            runs.extend((dialect, it, repaired[dialect]["proofs"].get(it)) for it in PROMISES)
        wrong.extend(f"repaired {name}, {tool}, {how}: {found}" for tool, how, found in runs if found != want)

        stages, said = zip(*(caught(faulty, column) for column in COLUMNS))
        if "".join(stages) != CAUGHT[name]:
            wrong.append(f"faulty {name} is caught at {''.join(stages)}, not {CAUGHT[name]}")
        for column, stage, reason in zip(COLUMNS, stages, said):
            if stage == "P":
                as_expected = reason == WHY[name][3 if column[0] == "dialect" else 2]
            else:
                expected = WHY[name][1 if column in RUST else 0]
                as_expected = stage == "-" or (expected and expected in reason)
            if not as_expected:
                wrong.append(f"faulty {name}, {column}: caught for another reason, {reason!r}")
        # The dialect's checks belong to the program, so no generator and no verdict changes them.
        proved = faulty["dialect"]["proofs"].get("safe", {})
        for level, found in faulty["dialect"]["unproved"].items():
            if "ran" in proved and found != proved:
                wrong.append(f"faulty {name}: {level} gives {found}, and the proved program {proved}")
        for version in entry if name == "dangling" else ():
            for dialect in DIALECTS:
                if RAW not in entry[version][dialect]["unanswered"].get("reason", ""):
                    wrong.append(f"{version} {name}, {dialect}: the default tactic should not reach a raw pointer")
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="the installation that holds bin/rattle-host")
    parser.add_argument("work", type=Path, help="a directory to create")
    parser.add_argument("--only", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "needs Apple Silicon")
    args.work.mkdir(parents=True)
    checker = Checker(args.prefix.resolve(strict=True), args.work.resolve())
    record = {}
    try:
        check(checker, args.only, record)
    finally:
        tools = {"compiler": digest(checker.compiler), "emitter": digest(checker.driver.EMITTER),
                 "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
                 "macOS": platform.mac_ver()[0]}
        (args.work / "results.json").write_text(json.dumps({"tools": tools, "cases": record}, indent=1,
                                                           ensure_ascii=False) + "\n", encoding="utf-8")
    wrong = judge(record)
    print("\n".join(wrong) or f"PASS {len(record)} faults and their repairs")
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
