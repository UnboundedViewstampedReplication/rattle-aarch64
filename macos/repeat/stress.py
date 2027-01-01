#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run each program of build.py many times, a few at once, then run the first failure of each again alone."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import functools
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import resource
import signal
import subprocess
import sys
import tempfile
import threading
import time

import expected

TIMEOUT = 300   # seconds for one process. A busy machine is slow, and that is no failure.
MAC = Path(__file__).resolve().with_name("mac.json")
KEPT = 4000     # characters of a failed run's output
SAMPLE = "/usr/bin/sample"
SAMPLE_WAIT = 60


def threads(pid):
    """What each thread of a process waits for, to tell a hang from a slow run."""
    if platform.system() == "Darwin":
        try:
            said = subprocess.run([SAMPLE, str(pid), "1", "-mayDie", "-file", "/dev/stdout"], timeout=SAMPLE_WAIT,
                                  capture_output=True, text=True, errors="replace")
        except subprocess.TimeoutExpired:  # such as while macOS asks for a password to allow it
            return f"{SAMPLE} gave no answer in {SAMPLE_WAIT} seconds"
        return said.stdout or said.stderr
    found = []
    for task in sorted(Path(f"/proc/{pid}/task").glob("*")):
        try:
            state, = re.findall(r"^State:\s+(.*)$", (task / "status").read_text(), re.M)
            found.append(f"{task.name} {state}, system call {(task / 'syscall').read_text().strip()}")
        except OSError as error:
            found.append(f"{task.name} {error}")
    return "\n".join(found)


def run(command, folder, timeout, signals=()):
    """One process, which gets each of the signals once it has printed one more line."""
    work = folder / "work"
    work.mkdir()
    with open(folder / "out", "w+b") as out, open(folder / "err", "w+b") as err:
        start = time.monotonic()
        child = subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        sent, pause, stuck = 0, 0.001, None
        while True:
            pid, status, used = os.wait4(child.pid, os.WNOHANG)
            seconds = time.monotonic() - start
            if pid:
                break
            if sent < len(signals) and (folder / "out").read_bytes().count(b"\n") > sent:
                os.kill(child.pid, signals[sent])
                sent, pause = sent + 1, 0.001
            if seconds > timeout and stuck is None:
                stuck = threads(child.pid)
                child.kill()
            time.sleep(pause)
            pause = min(pause * 1.5, 0.02)
        child.returncode = os.waitstatus_to_exitcode(status)
    return {"status": child.returncode if child.returncode >= 0 else 128 - child.returncode,
            "seconds": round(seconds, 3), "processor_seconds": round(used.ru_utime + used.ru_stime, 3),
            "stdout": (folder / "out").read_text(encoding="utf-8", errors="replace"),
            "stderr": (folder / "err").read_text(encoding="utf-8", errors="replace"), "stuck": stuck}


@functools.lru_cache(maxsize=None)
def seeded(name, seed):
    """The arguments, the signals to send and the right output of one of our own programs."""
    if name == "guest":
        return [str(seed)], (), expected.guest(seed)
    sent = expected.signals(seed)
    names = "".join(f"{it}\n" for it in ["ready", *sent, "Terminate"])
    return [], tuple(signal.Signals[expected.SIGNALS[it]] for it in sent) + (signal.SIGTERM,), names


def attempt(program, said, seed, timeout, temporary=None):
    """Runs a program once, and says what is wrong if anything is."""
    with tempfile.TemporaryDirectory(dir=temporary) as made:
        folder = Path(made).resolve()
        if said["seeded"]:
            arguments, signals, output = seeded(said["name"], seed)
        else:
            arguments = said["arguments"] or [str(folder / "work")]
            signals = [signal.Signals["SIG" + said["signal"]]] if said["signal"] else ()
            output = said["output"]
        found = run([program, *arguments], folder, timeout, signals)
    if found["stuck"] is not None:
        why = f"no end after {timeout} seconds, with {found['processor_seconds']} of processor time"
    elif found["status"] != said["status"]:
        why = f"status {found['status']}, not {said['status']}"
    elif found["stdout"] != output:
        pairs = enumerate(zip(found["stdout"].splitlines() + [None], output.splitlines() + [None]), 1)
        line, (got, right) = next(((n, pair) for n, pair in pairs if pair[0] != pair[1]), (0, ("other line ends", "")))
        why = f"line {line} is {got!r}, not {right!r}"
    else:
        why = None
    return why, found


def shown(why, found):
    kept = {key: found[key][:KEPT] for key in ("stdout", "stderr", "stuck") if found[key]}
    return {"why": why, "status": found["status"], "seconds": found["seconds"],
            "processor_seconds": found["processor_seconds"], **kept}


class Stress:
    def __init__(self, folder, programs, seed, repeat, timeout, temporary=None):
        self.folder, self.programs, self.timeout, self.temporary = folder, programs, timeout, temporary
        self.plan = [(label, number) for label in sorted(programs) for number in range(repeat)]
        random.Random(seed).shuffle(self.plan)
        self.seeds = {(label, number): random.Random(f"{seed} {programs[label]['name']} {number}").getrandbits(64)
                      for label, number in self.plan if programs[label]["seeded"]}
        # Two of a program that binds a fixed port can't run at once.
        self.turns = {said["name"]: threading.Lock() for said in programs.values() if said["alone"]}
        self.done, self.running, self.most, self.lock = {}, 0, 0, threading.Lock()

    def once(self, label, number):
        return attempt(self.folder / label, self.programs[label], self.seeds.get((label, number)), self.timeout,
                       self.temporary)

    def one(self, place):
        label, number = self.plan[place]
        turn = self.turns.get(self.programs[label]["name"])
        if turn:
            turn.acquire()
        try:
            with self.lock:
                self.running += 1
                self.most = max(self.most, self.running)
            try:
                why, found = self.once(label, number)
            finally:
                with self.lock:
                    self.running -= 1
        finally:
            if turn:
                turn.release()
        if why:
            print(f"FAIL {label} run {number}: {why}", file=sys.stderr, flush=True)
        self.done[label, number] = place, why, found

    def together(self, jobs):
        with ThreadPoolExecutor(jobs) as pool:
            for _ in pool.map(self.one, range(len(self.plan))):
                pass

    def report(self, again):
        """The runs of each program. Its first failure runs again here, beside no other program of ours."""
        programs = {}
        for label, said in sorted(self.programs.items()):
            runs = [self.done[key] for key in sorted(self.done) if key[0] == label]
            failures = sorted((place, self.plan[place][1], why, found) for place, why, found in runs if why)
            programs[label] = {
                "sha256": hashlib.sha256((self.folder / label).read_bytes()).hexdigest(),
                "passed": len(runs) - len(failures), "failed": len(failures),
                "seconds": [found["seconds"] for _, _, found in runs],
                "most_processor_seconds": max(found["processor_seconds"] for _, _, found in runs)}
            if "why" in said:
                programs[label]["differs_from_linux"] = said["why"]
            if said["seeded"]:
                programs[label]["seeds"] = [self.seeds[key] for key in sorted(self.done) if key[0] == label]
            if failures:
                place, number, why, found = failures[0]
                alone = [self.once(label, number) for _ in range(again)]
                wrong = [shown(*it) for it in alone if it[0]]
                print(f"ALONE {label} run {number}: {again - len(wrong)} of {again} passed", file=sys.stderr,
                      flush=True)
                programs[label]["failures"] = [{"run": n, "place": at, "why": it} for at, n, it, _ in failures]
                programs[label]["first_failure"] = {
                    "run": number, "place": place, "seed": self.seeds.get((label, number)), **shown(why, found),
                    "alone": {"runs": again, "passed": again - len(wrong), "first_wrong": wrong[0] if wrong else None}}
        return programs


def packed(report):
    """JSON with each list of numbers on one line."""
    text = json.dumps(report, indent=1, ensure_ascii=False)
    return re.sub(r"\[[\d.,\s]+\]", lambda it: re.sub(r"\s+", " ", it[0]).replace("[ ", "[").replace(" ]", "]"), text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="the programs for this host, with their programs.json")
    parser.add_argument("--repeat", type=int, default=100, help="runs of each program (default 100)")
    parser.add_argument("--jobs", type=int, default=4, help="how many programs run at once (default 4)")
    parser.add_argument("--timeout", type=float, default=TIMEOUT, help=f"seconds for one process (default {TIMEOUT})")
    parser.add_argument("--again", type=int, default=20, help="runs of a first failure alone (default 20)")
    parser.add_argument("--seed", type=int, help="gives the order and every other seed (default: a new one)")
    parser.add_argument("--only", action="append", metavar="TEXT", help="the programs whose name contains this")
    parser.add_argument("--temporary", type=Path, help="where to make the temporary folders")
    parser.add_argument("--output", type=Path, help="a new file for the report")
    args = parser.parse_args()
    if min(args.repeat, args.jobs, args.again) < 1 or args.timeout <= 0:
        parser.error("use positive numbers")
    if args.output and args.output.exists():
        parser.error("choose a new file for the report")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    folder = args.folder.resolve(strict=True)
    built = json.loads((folder / "programs.json").read_text(encoding="utf-8"))
    # Three programs of the library ask for what only Linux has. On a Mac they have to repeat these answers.
    known = json.loads(MAC.read_text(encoding="utf-8")) if platform.system() == "Darwin" else {}
    programs = {label: {**said, **known.get(said["name"], {})} for label, said in built["programs"].items()
                if not args.only or any(text in label for text in args.only)}
    if not programs:
        parser.error("no program has such a name")
    seed = args.seed if args.seed is not None else random.SystemRandom().getrandbits(32)
    print(f"{len(programs)} programs, {args.repeat} runs each, {args.jobs} at once, seed {seed}", file=sys.stderr,
          flush=True)
    stress = Stress(folder, programs, seed, args.repeat, args.timeout, args.temporary)
    load, start = os.getloadavg()[0], time.monotonic()
    stress.together(args.jobs)
    took, after = time.monotonic() - start, os.getloadavg()[0]
    found = stress.report(args.again)
    failed = sum(it["failed"] for it in found.values())
    report = {
        "system": platform.system(), "release": platform.mac_ver()[0] or platform.release(),
        "machine": platform.machine(), "processors": os.cpu_count(), "proved": False,
        **{key: value for key, value in built.items() if key != "programs"},
        "seed": seed, "repeat": args.repeat, "jobs": args.jobs, "most_at_once": stress.most,
        "timeout_seconds": args.timeout, "seconds": round(took, 1), "load": [round(load, 1), round(after, 1)],
        "runs": len(stress.plan), "failed": failed, "programs": found}
    text = packed(report) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    print(f"{len(stress.plan) - failed} of {len(stress.plan)} runs passed in {took:.0f} seconds", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
