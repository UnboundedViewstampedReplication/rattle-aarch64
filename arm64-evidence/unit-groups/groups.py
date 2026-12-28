#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The compiler's own unit groups on a Mac and on ARM64 Linux.

  groups.py sources ACTIONS                   the generated source files that `mac` needs from the Linux build
  groups.py mac ACTIONS GENERATED KIT OUT     replay Bazel's compile steps of each group's harnesses with KIT's
                                              compiler, on the Mac, and run the tests
  groups.py linux LOG OUT                     read the log of `bazel test --test_output=all` over the groups
  groups.py table MAC LINUX                   totals per group and host

ACTIONS is `bazel aquery --output=jsonproto 'deps(GROUPS)'` under the arm64 view, so the crates, their
files and their words are the ones that the BUILD files and rules give Linux. GENERATED holds the files that
`sources` names, at those paths. KIT has bin/rattle-host of this checkout.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[1] / "rattle"
OUTPUTS = ("--output", "--codegen-output", "--export-output")
# The steps that write code. A contracts or theorem step of the same target is no part of a program.
STEPS = ("RattleInterface", "RattleBodies", "RattleObject", "RattleMir", "RattleLink", "RattleTestList",
         "RattlePublish", "Symlink")


class Failed(Exception):
    pass


class Actions:
    def __init__(self, path):
        found = json.loads(path.read_text())
        fragments = {it["id"]: it for it in found["pathFragments"]}

        def whole(ident):
            names = []
            while ident:
                names.append(fragments[ident]["label"])
                ident = fragments[ident].get("parentId")
            return "/".join(reversed(names))

        artifacts = {it["id"]: whole(it["pathFragmentId"]) for it in found["artifacts"]}
        labels = {it["id"]: it["label"] for it in found["targets"]}
        sets = {it["id"]: it for it in found.get("depSetOfFiles", [])}
        self.producer, self.groups = {}, {}
        for action in found["actions"]:
            action["label"] = labels[action["targetId"]]
            action["outputs"] = [artifacts[it] for it in action.get("outputIds", [])]
            if action["mnemonic"] == "TestRunner":
                self.groups[action["label"]] = int(action["arguments"][-1]) if action["arguments"][-1].isdigit() else 60
            if action["mnemonic"] == "Symlink":
                # Its one input, through the sets that Bazel writes it as.
                todo, inputs = list(action.get("inputDepSetIds", [])), []
                while todo:
                    part = sets[todo.pop()]
                    inputs += [artifacts[it] for it in part.get("directArtifactIds", [])]
                    todo += part.get("transitiveDepSetIds", [])
                action["inputs"] = inputs
            for output in action["outputs"]:
                self.producer[output] = action

    def output(self, label, mnemonic):
        """What this step of the target writes first. A target with `.tests` in its name is a label of its own."""
        for path, action in self.producer.items():
            if action["label"] == label and action["mnemonic"] == mnemonic:
                return path
        raise Failed(f"no {mnemonic} of {label}")

    @staticmethod
    def inputs(action):
        if action["mnemonic"] == "Symlink":
            return [it for it in action["inputs"] if it.startswith("bazel-out/")]
        words = action["arguments"]
        if action["mnemonic"] == "RattlePublish":
            return [words[-2]]
        return [word for before, word in zip(words, words[1:])
                if word.startswith("bazel-out/") and before not in OUTPUTS and word != words[0]]

    def needed(self, path, found=None, missing=None):
        """The actions that make `path`, dependencies first, and the files that none of them makes."""
        found, missing = {} if found is None else found, set() if missing is None else missing
        action = self.producer.get(path)
        if action is None:
            missing.add(path)
        elif action["mnemonic"] not in STEPS:
            if any(path.endswith(it) for it in (".rs", ".rt", ".antt")):
                missing.add(path)
            else:
                raise Failed(f"foreign code or another tool: {action['mnemonic']} of {action['label']}")
        elif action["outputs"][0] not in found:
            for it in self.inputs(action):
                self.needed(it, found, missing)
            found[action["outputs"][0]] = action
        return found, missing


class Replay:
    def __init__(self, actions, generated, compiler, out):
        self.actions, self.generated, self.compiler, self.out = actions, generated, compiler, out
        self.done, self.locks, self.lock = {}, {}, threading.Lock()

    def path(self, word):
        if not word.startswith("bazel-out/"):
            return word
        made = self.out / word
        return str(made if word in self.actions.producer and self.actions.producer[word]["mnemonic"] in STEPS
                   else self.generated / word)

    def run(self, action):
        first = action["outputs"][0]
        with self.lock:
            lock = self.locks.setdefault(first, threading.Lock())
        with lock:
            if first not in self.done:
                self.done[first] = self.step(action)
            if self.done[first]:
                raise Failed(self.done[first])

    def step(self, action):
        output = self.out / action["outputs"][0]
        output.parent.mkdir(parents=True, exist_ok=True)
        if action["mnemonic"] in ("Symlink", "RattlePublish"):
            source, = self.actions.inputs(action)
            shutil.copyfile(self.path(source), output)
            return None
        words = [self.path(it) for it in action["arguments"][1:]]
        if action["mnemonic"] == "RattleLink":
            words += ["--target", "aarch64-macos"]
        done = subprocess.run([self.compiler, *words], cwd=RATTLE, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=3600)
        if done.returncode:
            lines = [it for it in done.stderr.splitlines() if it.startswith("error")]
            return f"{words[0]} of {action['label']}: {lines[0] if lines else done.stderr[-200:]}"
        return None

    def make(self, path):
        found, missing = self.actions.needed(path)
        absent = sorted(it for it in missing if not (self.generated / it).is_file())
        if absent:
            raise Failed(f"a generated file isn't in GENERATED: {absent[0]}")
        for action in found.values():
            self.run(action)
        return self.out / path

    def harness(self, label):
        image = self.make(self.actions.output(label, "RattleLink"))
        linked = image.with_name(image.name + ".mac")
        done = subprocess.run(["/bin/sh", RATTLE / "compiler/backend/aarch64/macos/link.sh", image, linked],
                              capture_output=True, text=True)
        if done.returncode:
            raise Failed(f"link for the Mac: {done.stderr.strip()[-300:]}")
        return linked


def run_tests(harness, io_harness, tests, seconds):
    """What run_tests.sh of Bazel does with a list, a process for each test."""
    found = {"passed": [], "failed": {}, "ignored": []}
    for row in tests:
        ident, name, expected = (row + [""])[:3]
        if expected == "ignored":
            found["ignored"].append(name)
            continue
        for make in (harness, io_harness):
            with tempfile.TemporaryDirectory() as empty:
                try:
                    done = subprocess.run([make(), ident], cwd=empty, stdin=subprocess.DEVNULL,
                                          capture_output=True, timeout=seconds)
                    status = done.returncode
                except subprocess.TimeoutExpired:
                    status = "timeout"
            if status != 52:
                break
        panicked = status == -signal.SIGILL
        if (expected == "panics" and panicked) or (expected not in ("panics",) and status == 50):
            found["passed"].append(name)
        else:
            found["failed"][name] = {-signal.SIGILL: "panicked", -signal.SIGTRAP: "ran out of room",
                                     50: "didn't panic", 51: "returned an error", 52: "no such test",
                                     }.get(status, f"status {status}")
    return found


def sources(args):
    actions = Actions(args.actions)
    every = set()
    for group in actions.groups:
        try:
            for harness in ("_harness", "_io_harness"):
                every |= actions.needed(actions.output(group + harness, "RattleLink"))[1]
        except Failed as error:
            print(f"# {group}: {error}", file=sys.stderr)
    print("\n".join(sorted(every)))


def mac(args):
    actions = Actions(args.actions)
    out = args.out.resolve()
    replay = Replay(actions, args.generated.resolve(), args.kit.resolve() / "bin/rattle-host", out)

    def one(label):
        try:
            plain = replay.harness(label + "_harness")
            # The list is that of the crate with its tests, which the harness is built over.
            words = actions.producer[actions.output(label + "_harness", "RattleInterface")]["arguments"]
            interface, = [it for it in words if it.endswith(".tests.rti")]
            owner = actions.producer[interface]["label"]
            listing = replay.make(actions.output(owner, "RattleTestList"))
            tests = [line.split(None, 3) for line in listing.read_text().splitlines()]
            row = run_tests(lambda: plain, lambda: replay.harness(label + "_io_harness"), tests, actions.groups[label])
        except Failed as error:
            row = {"not_run": str(error)}
        print(label, summary(row), flush=True)
        return label, row

    wanted = args.groups or sorted(actions.groups)
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        record = dict(pool.map(one, wanted))
    (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")


def parse_log(text):
    """Each group's block of `--test_output=all`, and what didn't build."""
    record = {}
    for label, block in re.findall(r"^=+ Test output for (//\S+):\n(.*?)^=+$", text, re.M | re.S):
        row = {"passed": re.findall(r"^ok      (.+)$", block, re.M),
               "failed": dict(re.findall(r"^FAILED  (.+?): (.+)$", block, re.M)),
               "ignored": re.findall(r"^ignored (.+)$", block, re.M)}
        total = re.search(r"^(\d+) passed, (\d+) failed$", block, re.M)
        if not total or (int(total[1]), int(total[2])) != (len(row["passed"]), len(row["failed"])):
            row = {"not_run": "the log has no totals that fit: " + block.strip()[-200:]}
        record[label] = row
    for label, state in re.findall(r"^(//\S+)\s+(?:\(cached\) )?(FAILED TO BUILD|NO STATUS|TIMEOUT)", text, re.M):
        record[label] = {"not_run": state.lower()}
    return record


def summary(row):
    if "not_run" in row:
        return "not run: " + row["not_run"]
    return f"{len(row['passed'])} passed, {len(row['failed'])} failed, {len(row['ignored'])} ignored"


def table(args):
    records = {host: json.loads(path.read_text()) for host, path in (("Mac", args.mac), ("Linux", args.linux))}
    every = sorted(set().union(*records.values()))
    totals = {host: dict(groups=0, passed=0, failed=0, ignored=0, not_run=0) for host in records}
    print("group\tMac\tARM64 Linux")
    for label in every:
        cells = []
        for host, record in records.items():
            row = record.get(label, {"not_run": "not in the record"})
            total = totals[host]
            if "not_run" in row:
                total["not_run"] += 1
            else:
                total["groups"] += 1
                for key in ("passed", "failed", "ignored"):
                    total[key] += len(row[key])
            cells.append(summary(row))
        print(label, *cells, sep="\t")
    for label in every:
        rows = [record.get(label, {}) for record in records.values()]
        if all("passed" in r for r in rows):
            names = [set(r["passed"]) | set(r["failed"]) | set(r["ignored"]) for r in rows]
            if names[0] != names[1]:
                print(f"# {label}: the hosts list different tests: {sorted(names[0] ^ names[1])[:5]}")
    for host, total in totals.items():
        print(f"# {host}: {total['groups']} groups ran, {total['passed']} passed, {total['failed']} failed, "
              f"{total['ignored']} ignored, {total['not_run']} groups not run, of {len(every)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="do", required=True)
    for name, words in (("sources", ("actions",)), ("mac", ("actions", "generated", "kit", "out")),
                        ("linux", ("log", "out")), ("table", ("mac", "linux"))):
        command = commands.add_parser(name)
        for word in words:
            command.add_argument(word, type=Path)
        if name == "mac":
            command.add_argument("--jobs", type=int, default=4)
            command.add_argument("groups", nargs="*")
    args = parser.parse_args()
    if args.do == "sources":
        sources(args)
    elif args.do == "mac":
        mac(args)
    elif args.do == "linux":
        args.out.write_text(json.dumps(parse_log(args.log.read_text(errors="replace")), indent=1) + "\n")
    else:
        table(args)


if __name__ == "__main__":
    main()
