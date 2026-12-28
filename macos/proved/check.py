#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove, build and run upstream's test programs with an installed Rattle, on Apple Silicon.

  check.py run PREFIX WORK [--only ID...] [--jobs N]   go through the corpus, or go on with it
  check.py control PREFIX WORK                         have the real tools fail at each stage in turn
  check.py replay PREFIX WORK                          build the kept MIR again and compare
  check.py judge RECORD                                check a record and count its outcomes

PREFIX is the installation that holds bin/rattle-host. WORK keeps each program's checked MIR.
"""
import argparse
import collections
import concurrent.futures
import hashlib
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
import time
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RATTLE = ROOT / "rattle"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "arm64-evidence/common"))
import corpus
import declared

PROTOCOL = "declared"  # as upstream's own test runs the program
LIMIT = 3600  # seconds for one step of a proof
NOT_REACHED = {"outcome": "not reached"}
# The outcomes of each stage. The next stage is reached only after the first of them.
STAGES = {"proof": ("accepted", "refused", "failed"), "code": ("built", "refused", "failed"),
          "run": ("same", "differs", "timeout")}
execute = subprocess.run  # The driver sees a replacement, see `Checker.step`.


def require(holds, message):
    if not holds:
        raise ValueError(message)


def digest(path):
    return corpus.digest(Path(path).read_bytes())


class Stopped(Exception):
    """A step of the compiler that gave no result. A status of 1 is its answer to a program that it refuses."""

    def __init__(self, action, status, text):
        super().__init__(f"{action} ended with {status}: {text[-2000:]}")
        self.found = {"outcome": "refused" if status == 1 else "failed", "at": action, "reason": reason(text)}
        if status != 1:
            self.found["status"] = status


def reason(text):
    """The errors in a compiler's report, or else its last line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    errors = [line for line in lines if re.match(r"error\b|goal ", line)]
    return errors[:6] or lines[-1:]


def inventory(rattle=RATTLE):
    """The frozen programs that upstream proves, each with its package, root, crate and direct dependencies, and the others."""
    frozen = {case["id"]: case for case in corpus.load(corpus.MANIFEST)["cases"]}
    eligible, others = [], []
    for path, package, _, programs, _ in declared.candidates(rattle):
        case = frozen.get(corpus.case_id(path))
        if case is None:
            continue
        if not all(rule.get("proved", True) for rule in programs.values()):
            others.append(case["id"])
            continue
        deps = {dep.removeprefix("//library/") for rule in programs.values() for dep in rule.get("deps") or []}
        names = {name.partition(".")[0] for name in programs}
        require(len(names) == 1, f"{path}: two crates")
        eligible.append({"case": case, "package": package, "root": path, "crate": names.pop(),
                         "deps": ["core", *sorted(deps - {"core"})]})
    return eligible, others


class Checker:
    """The installed driver, with one proof of the library for all programs."""

    def __init__(self, prefix, work, rattle=RATTLE):
        self.prefix, self.work, self.rattle = prefix, work, rattle
        self.share, self.compiler = prefix / "share/rattle", prefix / "bin/rattle-host"
        os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0")
        sys.path.insert(0, str(self.share / "host"))
        import build
        import proof
        self.driver, self.proof = build, proof
        self.base, self.done = work / "library", None
        for name in ("mir", "rows", "logs"):
            (work / name).mkdir(parents=True, exist_ok=True)
        self.watcher = work / "watch"
        execute(["/usr/bin/clang", "-O2", "-Wall", "-Werror", HERE / "watch.c", "-o", self.watcher], check=True)
        self.tools = {"compiler": digest(self.compiler), "checker": digest(self.compiler.with_name("antt-core")),
                      "emitter": digest(self.driver.EMITTER), "logic": digest(self.share / "logic/hashes"),
                      "driver": {it.name: digest(it) for it in (Path(build.__file__), Path(proof.__file__))}}

    def crates(self, root, name, deps):
        names = self.driver.cross.LIBRARY
        return [(it, self.share / "library" / it / "src/lib.rt", below) for it, below in names.items()] + [(name, root, deps)]

    def step(self, command, cwd=None, check=False, stdin=None, **options):
        """Stands in for `subprocess.run` in the driver. It skips a step that the library's proof has already run."""
        words = [str(word) for word in command]
        if words[0] != str(self.compiler):
            return execute(command, cwd=cwd, check=check, stdin=stdin, stderr=subprocess.PIPE, **options)
        # The logic step is the same for every program and only names it.
        key = [*words[:3], "", *words[4:]] if words[1] == "logic" else words
        if self.done is not None and key in self.done:
            return subprocess.CompletedProcess(command, 0)
        started = time.monotonic()
        try:
            result = execute(words, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=LIMIT)
            status, text = result.returncode, result.stderr
        except subprocess.TimeoutExpired:
            status, text = f"no answer in {LIMIT} s", ""
        with (Path(cwd) / "steps.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"command": key, "seconds": round(time.monotonic() - started, 1), "status": status,
                                  "said": text}) + "\n")
        if status:
            raise Stopped(words[1], status, text)
        return subprocess.CompletedProcess(command, 0)

    def verify(self, crates, folder, projects):
        return self.proof.verify(self.compiler, self.share, crates, folder, projects=projects)

    def prove_library(self):
        """One whole run of the driver's proof, whose library steps the corpus then shares."""
        record = self.base / "library.json"
        if not record.exists():
            shutil.rmtree(self.base, ignore_errors=True)
            self.base.mkdir()
            shutil.copyfile(ROOT / "macos/hello.rt", self.base / "hello.rt")
            mir = self.verify(self.crates(Path("hello.rt"), "hello", ["core", "std"]), self.base, {})
            steps = [json.loads(line) for line in (self.base / "steps.jsonl").read_text(encoding="utf-8").splitlines()]
            for it in self.base.glob("*.cache"):
                shutil.rmtree(it)
            files = {it.name: digest(it) for it in sorted(self.base.iterdir()) if it.suffix not in (".jsonl", ".json") and it.is_file()}
            library = [it["command"] for it in steps[:-2]]
            require([it["command"][1] for it in steps[-2:]] == ["theorem", "verdict"], "the driver has other steps")
            record.write_text(json.dumps({"tools": self.tools, "commands": library, "files": files,
                                          "seconds": sum(it["seconds"] for it in steps[:-2]), "mir": corpus.digest(mir)}))
        kept = json.loads(record.read_text(encoding="utf-8"))
        require(kept["tools"] == self.tools, "WORK holds a library proof of other tools")
        for name, sha in kept["files"].items():
            require(digest(self.base / name) == sha, f"{name} of the library's proof has changed")
        self.done, self.library = kept["commands"], kept

    def lay_out(self, folder, entry):
        """The program's sources, as frozen, and the library's proof beside them."""
        above = Path(entry["root"]).parent
        for source in entry["case"]["sources"]:
            path = folder / Path(source["path"]).relative_to(above)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((self.rattle / source["path"]).read_bytes())
            require(digest(path) == source["sha256"], f"{source['path']} isn't as frozen")
        (folder / "checked").symlink_to(self.base / "checked")
        for name in self.library["files"]:
            if name.partition(".")[0] in self.driver.cross.LIBRARY:
                os.link(self.base / name, folder / name)

    def one(self, entry):
        case = entry["case"]
        kept = self.work / "rows" / f"{case['label']}.json"
        if kept.exists():
            return json.loads(kept.read_text(encoding="utf-8"))
        row = self.go_through(entry)
        temporary = kept.with_suffix(".new")
        temporary.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
        temporary.rename(kept)
        return row

    def go_through(self, entry):
        """The three stages, each only after the one before it has passed."""
        case = entry["case"]
        row = {"id": case["id"], "proof": NOT_REACHED, "code": NOT_REACHED, "run": NOT_REACHED}
        with tempfile.TemporaryDirectory(dir=self.work) as top:
            folder = Path(top).resolve()
            self.lay_out(folder, entry)
            started = time.monotonic()
            mir = self.prove(entry, folder, row)
            row["proof"]["seconds"] = round(time.monotonic() - started, 1)
            if (folder / "steps.jsonl").exists():
                shutil.copyfile(folder / "steps.jsonl", self.work / "logs" / f"{case['label']}.jsonl")
            if mir is not None:
                (self.work / "mir" / f"{case['label']}.mir").write_bytes(mir)
                program = self.build(mir, folder, row)
                if program is not None:
                    row["run"] = self.start(program, case)
        return row

    def prove(self, entry, folder, row):
        """The driver's verdict on a program, which is the MIR that it accepted, with what that rests on."""
        case = entry["case"]
        specs, proofs = self.proof.proof_files(self.rattle / entry["package"])
        # A program's own proofs name its crate as upstream does. The others are named as for the frozen results.
        name = entry["crate"] if specs or proofs else case["label"]
        projects = {name: (specs, proofs)} if specs or proofs else {}
        row["proof"] = {"outcome": "accepted"}
        if projects:
            row["proof"]["crate"] = name
            row["proof"]["own"] = {file: digest(path) for file, path in {
                **{f"specs/{it}": path for it, path in specs.items()},
                **{f"proofs/{it}": path for it, path in proofs.items()}}.items()}
        try:
            mir = self.verify(self.crates(Path(Path(entry["root"]).name), name, entry["deps"]), folder, projects)
        except Stopped as stopped:
            row["proof"] |= stopped.found
            require(not (folder / "program.mir").exists(), f"{case['id']} was refused and has MIR")
            return None
        steps = [json.loads(line) for line in (folder / "steps.jsonl").read_text(encoding="utf-8").splitlines()]
        require([it["command"][1] for it in steps] == ["theorem", "verdict"], f"{case['id']} ran other steps")
        # The compiler lists here which axioms the proofs use. There is no file if they use none.
        listed = folder / "program.mir.axioms"
        row["mir"] = {"sha256": corpus.digest(mir), "bytes": len(mir)}
        row["assumes"] = {"axioms": listed.read_text(encoding="utf-8") if listed.exists() else "",
                          "notes": [line for it in steps for line in it["said"].splitlines() if line.strip()]}
        return mir

    def build(self, mir, folder, row):
        """The driver's own steps from the MIR to a signed program. The emitter gets nothing but the MIR."""
        image, program = folder / "image.s", folder / "program"
        # The driver compares these again later, so an emitter that changed meanwhile is refused.
        checked = {self.driver.EMITTER: bytes.fromhex(self.tools["emitter"])}
        cross = self.driver.cross
        steps = {"emit": lambda: self.driver.emit_mir(folder, image, mir, checked),
                 "check": lambda: cross.check_image(image),
                 "link": lambda: execute(["/bin/sh", cross.LINK, image, program], cwd=folder, check=True,
                                         stdin=subprocess.DEVNULL, capture_output=True),
                 "signature": lambda: execute(["/usr/bin/codesign", "--verify", "--strict", program], check=True,
                                              capture_output=True)}
        for name, step in steps.items():
            try:
                step()
            except subprocess.CalledProcessError as error:
                found = Stopped(name, error.returncode, (error.stderr or b"").decode(errors="replace")).found
                row["code"] = found
                return None
            except ValueError as error:
                row["code"] = {"outcome": "refused", "at": name, "reason": [str(error)]}
                return None
        row["code"] = {"outcome": "built", "assembly": digest(image), "program": digest(program)}
        return program

    def start(self, program, case):
        """One run, as upstream's test does it, compared with x86-64 Linux."""
        found = run(program, case, self.watcher, self.refused_limits)
        wrong = corpus.same(case, PROTOCOL, found, False)
        row = {"outcome": "timeout" if found["ending"] == "timeout" else "differs" if wrong else "same",
               "ending": found["ending"], "stdout": corpus.digest(found["stdout"]), "stderr": corpus.digest(found["stderr"])}
        if wrong:
            row["wrong"] = wrong
            row["lines"] = {it: changed(corpus.expected_bytes(case["expect"][PROTOCOL][it], self.rattle.parent), found[it])
                            for it in ("stdout", "stderr") if it in wrong}
        return row


def changed(wanted, got):
    """The first lines that differ, wanted and got."""
    pairs = zip(wanted.splitlines() + [b""] * 9, got.splitlines() + [b""] * 9)
    return [[it.decode(errors="backslashreplace")[:200] for it in pair] for pair in pairs if pair[0] != pair[1]][:3]


def run(program, case, watcher, without=()):
    """`corpus.execute`, but a program that is to die by a signal is traced, or macOS would keep a crash report of it."""
    protocol = case["protocols"][PROTOCOL]
    if not case["expect"][PROTOCOL]["ending"].startswith("signal"):
        return corpus.execute(program, protocol, without)
    prepare = corpus.limiter([it for it in protocol["ulimits"] if it not in without])
    with tempfile.TemporaryDirectory(prefix="rattle-proved-") as top:
        folder, scratch, paths = Path(top, "cwd"), Path(top, "scratch"), [Path(top, it) for it in ("scratch/output", "stderr", "how")]
        folder.mkdir()
        scratch.mkdir()
        words = [str(scratch) if it == corpus.SCRATCH else it for it in protocol["arguments"]]
        with paths[0].open("wb") as out, paths[1].open("wb") as err, paths[2].open("wb") as how:
            process = subprocess.Popen([watcher, str(how.fileno()), program, *words], cwd=folder, env=corpus.ENVIRONMENT,
                                       stdin=subprocess.DEVNULL, stdout=out, stderr=err, pass_fds=[how.fileno()],
                                       preexec_fn=prepare, start_new_session=True)
            try:
                status = process.wait(corpus.TIMEOUT)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                status = None
        said = paths[2].read_text()
        require(status is None or status == 0 and re.fullmatch(r"(exit|signal) \d+", said), f"no trace of {case['id']}: {said}")
        kind, _, number = ("timeout", "", "") if status is None else said.partition(" ")
        ending = {"timeout": "timeout", "exit": said}.get(kind) or f"signal {signal.Signals(int(number)).name}"
        return {"ending": ending, "stdout": paths[0].read_bytes(), "stderr": paths[1].read_bytes()}


def judge(record):
    """What is wrong with a record: a stage without the one before it, a reason that is missing, or a program that is."""
    wrong = []
    ids = [row["id"] for row in record["programs"]]
    eligible, _ = inventory()
    missing = {it["case"]["id"] for it in eligible} ^ set(ids)
    if missing or len(ids) != len(set(ids)):
        wrong.append(f"not one row for each eligible program: {', '.join(sorted(missing)) or 'one comes twice'}")
    for row in record["programs"]:
        reached = True
        for stage, outcomes in STAGES.items():
            outcome = row[stage]["outcome"]
            if outcome not in (outcomes if reached else ("not reached",)):
                wrong.append(f"{row['id']}: {stage} is {outcome!r}, though the stage before it {'passed' if reached else 'did not'}")
            if reached and outcome != outcomes[0] and not (row[stage].get("reason") or row[stage].get("wrong") or outcome == "timeout"):
                wrong.append(f"{row['id']}: {stage} is {outcome!r} for no reason")
            reached = reached and outcome == outcomes[0]
        accepted = row["proof"]["outcome"] == "accepted"
        if not accepted == ("mir" in row) == ("assumes" in row):
            wrong.append(f"{row['id']}: the proof is {row['proof']['outcome']}, and its MIR or what it assumes says otherwise")
    return wrong


def summary(record):
    """How many programs had each outcome of each stage, and every program that didn't pass all three."""
    lines = []
    for stage in STAGES:
        counts = collections.Counter(row[stage]["outcome"] for row in record["programs"])
        lines.append(f"{stage}: " + ", ".join(f"{count} {outcome}" for outcome, count in counts.most_common()))
    for row in record["programs"]:
        for stage, outcomes in STAGES.items():
            found = row[stage]
            if found["outcome"] not in (outcomes[0], "not reached"):
                at = f" at {found['at']}" if "at" in found else ""
                why = "; ".join(found.get("reason") or found.get("wrong") or [])
                lines.append(f"{row['id']}: {stage} {found['outcome']}{at}: {why}")
    return lines


def go(args):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "needs Apple Silicon")
    args.work.mkdir(parents=True, exist_ok=True)
    eligible, others = inventory()
    chosen = [it for it in eligible if not args.only or it["case"]["id"] in args.only]
    require(chosen, "no such program is eligible")
    checker = Checker(args.prefix.resolve(strict=True), args.work.resolve())
    checker.refused_limits = corpus.refused([it["case"] for it in eligible])
    rows = []
    with mock.patch.object(subprocess, "run", checker.step), concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        checker.prove_library()
        print("the library is proved", flush=True)
        for row in pool.map(checker.one, chosen):
            rows.append(row)
            print(len(rows), row["id"], *(row[it]["outcome"] for it in STAGES), flush=True)
    record = {
        "tools": checker.tools, "host": corpus.host() | {"macOS": platform.mac_ver()[0], "refused_limits": checker.refused_limits},
        "model": "aarch64-linux", "left_out_of_the_library": checker.proof.OMITTED,
        "library": {it: checker.library[it] for it in ("seconds", "files")}, "not_eligible": others, "programs": rows}
    corpus.write_json(args.work / "results.json", record, rows=("programs",))
    print("\n".join(summary(record)))


def control(args):
    """The example that promises the larger of two numbers, right, with its results swapped, with less MIR for the
    emitter, and with another number expected of it."""
    checker = Checker(args.prefix.resolve(strict=True), args.work.resolve())
    checker.refused_limits, checker.rattle = [], args.work.resolve() / "control"
    shutil.rmtree(checker.rattle, ignore_errors=True)
    text = (ROOT / "macos/package/dev/host/counterexample/larger.rt").read_text(encoding="utf-8")
    right, wrong = "{ b } else { a }", "{ a } else { b }"
    require(text.count(right) == 1, "the example has another body")
    empty, build = {"sha256": corpus.digest(b""), "size": 0}, checker.build

    def cut(mir, folder, row):
        # The driver compares the file with the bytes, so both have to be shorter for the emitter to see them.
        (folder / "program.mir").write_bytes(mir[:-1])
        return build(mir[:-1], folder, row)

    expected = {"right": ("accepted", "built", "same"), "swapped": ("refused", "not reached", "not reached"),
                "cut": ("accepted", "refused", "not reached"), "unexpected": ("accepted", "built", "differs")}
    with mock.patch.object(subprocess, "run", checker.step):
        checker.prove_library()
        for name, outcomes in expected.items():
            root = checker.rattle / name / "main.rt"
            root.parent.mkdir(parents=True)
            root.write_text(text.replace(right, wrong) if name == "swapped" else text, encoding="utf-8")
            output = root.with_name("stdout")
            output.write_bytes(b"9\n" if name == "unexpected" else b"7\n")
            wanted = {"sha256": digest(output), "size": 2, "file": str(output)}
            case = {"id": f"control/{name}", "label": f"control_{name}",
                    "sources": [{"path": f"{name}/main.rt", "sha256": digest(root)}],
                    "protocols": {PROTOCOL: {"arguments": ["3", "7"], "ulimits": []}},
                    "expect": {PROTOCOL: {"ending": "exit 0", "stdout": wanted, "stderr": empty}}}
            checker.build = cut if name == "cut" else build
            row = checker.go_through({"case": case, "package": name, "root": f"{name}/main.rt", "crate": name, "deps": ["core", "std"]})
            found = tuple(row[stage]["outcome"] for stage in STAGES)
            print(name, *found, json.dumps(row, ensure_ascii=False), flush=True)
            require(found == outcomes, f"{name}: expected {outcomes}")
            require(name != "cut" or row["code"]["reason"] == ["error: invalid verdict MIR"], "not the emitter's refusal")
    print("PASS each stage failed alone")


def replay(args):
    """The kept MIR alone gives the same assembly again."""
    checker = Checker(args.prefix.resolve(strict=True), args.work.resolve())
    record = corpus.load(args.work / "results.json")
    require(record["tools"] == checker.tools, "the record is of other tools")
    count = 0
    for row in record["programs"]:
        if row["code"]["outcome"] != "built":
            continue
        mir = (args.work / "mir" / f"{corpus.label(row['id'])}.mir").read_bytes()
        require(corpus.digest(mir) == row["mir"]["sha256"], f"{row['id']}: the kept MIR has changed")
        image = execute([checker.driver.EMITTER], input=mir, capture_output=True, check=True).stdout
        require(corpus.digest(image) == row["code"]["assembly"], f"{row['id']}: other assembly from the same MIR")
        count += 1
    print(f"PASS the kept MIR of {count} programs gives the recorded assembly")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    for name, function in (("run", go), ("control", control), ("replay", replay)):
        made = commands.add_parser(name)
        made.set_defaults(function=function)
        made.add_argument("prefix", type=Path)
        made.add_argument("work", type=Path)
        if name == "run":
            made.add_argument("--only", nargs="+", metavar="ID")
            made.add_argument("--jobs", type=int, default=1)
    judged = commands.add_parser("judge")
    judged.set_defaults(function=lambda args: judge(corpus.load(args.record)) or print("\n".join(summary(corpus.load(args.record)))))
    judged.add_argument("record", type=Path)
    args = parser.parse_args()
    wrong = args.function(args)
    if wrong:
        sys.exit("\n".join(wrong))


if __name__ == "__main__":
    main()
