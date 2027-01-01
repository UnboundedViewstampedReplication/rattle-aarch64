#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Kill the live hosts in every phase, on slow storage and under concurrent edits.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/recovery/check.py sweep
  RATTLE_PREFIX=/path/to/rattle python3 -B macos/recovery/check.py storm --kills 40

"sweep" kills one phase at a time, at every call that it makes to its storage. In
phases that read sources, someone also saves a file at each of these calls.
"storm" kills at random moments while clients, an owner and two editors go on.
After each kill the hosts start again, and what they hold is compared with what
they had acknowledged. Any loss or duplicate is printed, and the exit status is 1.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import queue
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "page"), str(HERE.parent / "trace")]
from editors import exchange  # noqa: E402
PEOPLE, FILES = ("owner", "ada", "bob"), ("main.rt", "part/lib.rt")
ACKED, REFUSED, OPEN = "acked", "refused", "open"  # open: the host died before it answered


def edit(folder, name, number):
    """Change one person's lines in both files. Someone else may write the same file just then."""
    def line(old):
        return (f"= {number % 2}; " if "=" in old[0] else "") + f"// {name} {number}\n"

    for path in FILES:
        target, saved = folder / path, folder / (path + ".saving")
        while True:
            text = target.read_text()
            there = re.sub(rf"(?:= \d; )?// {name} \d+\n", line, text)
            saved.write_text(there)
            exchange(saved, target)
            found = saved.read_text()
            if found == text:
                break
            while True:  # This edit did not start from that. Put it back, or what came later, and start again.
                exchange(saved, target)
                last = saved.read_text()
                if last == there:
                    break
                found, there = last, found
        saved.unlink()


def compile_all(prefix, work):
    """The library that slows and kills, and one program for each choice of marks."""
    subprocess.run(["xcrun", "clang", "-O2", "-dynamiclib", str(HERE / "storage.c"),
                    "-o", str(work / "storage.dylib")], check=True, timeout=600)
    (work / "programs").mkdir()
    for number in range(8):
        choice = f"{number:03b}"
        source = work / "sources" / choice
        shutil.copytree(HERE / "app", source)
        for name, mark in zip(PEOPLE, choice):
            edit(source, name, int(mark))
        subprocess.run([sys.executable, "-B", str(HERE.parent / "bootstrap/build.py"), prefix,
                        str(source / "app.crates"), "-o", str(work / "programs" / choice)],
                       check=True, timeout=1800)


class Run:
    """One folder of state, the hosts working on it, and what they acknowledged."""
    macos = HERE.parent  # Whose hosts are tested.
    keep_calls = None  # The calls that an undisturbed "keep" makes.

    def __init__(self, work, slow=0, stalled=0, every=0):
        self.work, self.storage = work, (slow, stalled, every)
        self.root = Path(tempfile.mkdtemp(prefix="run-", dir=work)).resolve()
        (self.root / "state/project").parent.mkdir()
        self.state = self.root / "state"
        shutil.copytree(HERE / "app", self.state / "project")
        (self.root / "tmp").mkdir()
        self.log = self.root / "calls"
        self.lock, self.process, self.waiting, self.numbers = threading.Lock(), None, {}, 0
        self.inputs, self.pays, self.ops = {}, {}, []  # what was asked, and the answers
        self.replay = True  # The journal, at each look. It runs every step again.
        self.edits, self.kept, self.tokens = dict.fromkeys(PEOPLE, 0), Counter(), {}
        self.keeps, self.faults = [], []

    # The process.

    def start(self, kill=0):
        environment = dict(os.environ, DYLD_INSERT_LIBRARIES=str(self.work / "storage.dylib"),
                           TMPDIR=str(self.root / "tmp"))
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(HERE / "host.py"), str(self.macos), str(self.work / "storage.dylib"),
             str(self.state), str(self.work / "programs"), str(self.log), *map(str, (kill, *self.storage))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=environment)
        line = self.process.stdout.readline()
        if not line:
            self.process.wait()
            return False
        self.port, self.token = json.loads(line)[2]
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()
        return True

    def listen(self, process):
        for line in process.stdout:
            number, *reply = json.loads(line)
            self.waiting[number].put(reply)
        process.wait()
        for reply in list(self.waiting.values()):
            reply.put((OPEN, None))

    def kill(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGKILL)
        self.process.wait()
        with suppress(OSError):  # A command may still be in the buffer.
            self.process.stdin.close()

    def stopped(self, phase, meanwhile):
        """Run a phase, and something else once the process has stopped in it. Did it stop?"""
        running, stop = threading.Thread(target=phase), False
        running.start()
        while running.is_alive() and not stop:
            _, status = os.waitpid(self.process.pid, os.WUNTRACED | os.WNOHANG)
            stop = status != 0 and os.WIFSTOPPED(status)
            time.sleep(0.005)
        if stop:
            meanwhile()
            self.process.send_signal(signal.SIGCONT)
        running.join()
        return stop

    def ask(self, *command):
        """One command to the keyed store or to the process itself."""
        reply = queue.Queue()
        with self.lock:
            self.numbers += 1
            number, self.waiting[self.numbers] = self.numbers, reply
            try:
                self.process.stdin.write(json.dumps([number, *command]) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):  # Killed, or already closed after a kill.
                return OPEN, None
        while True:
            try:
                return tuple(reply.get(timeout=1))
            except queue.Empty:
                if self.process.poll() is not None:
                    try:  # Its last words may still be in the pipe.
                        return tuple(reply.get(timeout=5))
                    except queue.Empty:
                        return OPEN, None

    def http(self, path, body, token=None):
        link = HTTPConnection("127.0.0.1", self.port, timeout=600)
        try:
            link.request("POST", path, json.dumps(body), {"X-Rattle-Token": token or self.token,
                                                         "Origin": f"http://127.0.0.1:{self.port}"})
            reply = link.getresponse()
            answer = json.loads(reply.read())
            return (ACKED if reply.status in (200, 202) else REFUSED), answer
        except (OSError, HTTPException, ValueError):
            return OPEN, None
        finally:
            link.close()

    # What people and clients do. Each notes the answer.

    def input(self, name):
        self.inputs[name] = OPEN
        self.inputs[name] = self.http("/api/action", {"action": name})[0]

    def save(self):
        self.edits["owner"] += 1
        edit(self.state / "project", "owner", self.edits["owner"])

    def add(self, name):
        status = REFUSED
        while status == REFUSED and name not in self.tokens:
            status, answer = self.http("/api/editors", {"name": name})
        self.ops.append(("add", status, name))
        if status == ACKED:
            self.tokens[name] = answer["token"]

    def edit(self, name):
        self.edits[name] += 1
        edit(self.state / "project.editors" / name, name, self.edits[name])

    def build(self, name):
        number = self.edits[name]
        status, answer = self.http("/api/editor/build", {}, self.tokens[name])
        self.ops.append(("build", status, answer["ticket"] if status == ACKED else None, name, number))
        return answer["ticket"] if status == ACKED else None

    def owner(self, what, **body):
        status, answer = self.http("/api/" + what, body)
        self.ops.append((what, status, *body.values(), answer.get("error") if status == REFUSED else None))
        return status

    def keep(self, name):
        number = self.edits[name]
        status = self.owner("keep", editor=name)
        self.keeps.append(("keep", status, name, self.edits[name]))
        if status == ACKED:
            self.kept[name] = max(self.kept[name], number)

    def pay(self, key, name):
        self.pays[name] = [key, OPEN]
        self.pays[name][1] = self.ask("pay", key, name)[0]

    def store(self, *command):
        status, _ = self.ask(*command)
        self.ops.append((command[0], status))
        return status

    # After a kill.

    def recover(self, when, kill=0):
        """Start again, look at everything, and repeat only what is found missing."""
        if not self.start(kill):
            return False
        for name in {*self.tokens, *(op[2] for op in self.ops if op[:2] == ("add", OPEN))}:
            status, token = self.ask("back", name)
            if status == REFUSED:
                self.fault("editor cannot come back", when, token)
                token = "lent-" + name
            self.tokens[name] = token
        if self.ask("settle")[0] == OPEN:
            return False
        report = self.look()
        if report is None:
            return False
        self.compare(report, when)
        for name, status in list(self.inputs.items()):
            if status == OPEN:
                self.inputs[name] = ACKED
                if not any(entry.startswith(name + ":") for entry in report["log"]):
                    self.input(name)  # The host can die again here, and leave it open again.
        for name, (key, status) in list(self.pays.items()):
            if status == OPEN:
                self.pays[name][1] = ACKED
                if not any(entry.startswith(name + ":") for entry in report["keys"].get(key, [])):
                    self.pay(key, name)
        while self.send():
            pass
        return self.ask("calls")[0] == ACKED

    def look(self, what="report"):
        status = REFUSED
        while status == REFUSED:  # Slow storage can refuse a look, too.
            status, answer = self.ask(what, *([self.replay] if what == "report" else []))
        return answer

    def send(self):
        """Send what may be sent. For each effect in review the owner looks whether it arrived."""
        now = self.look("sent")
        if now is None or all(effect[4] == "done" for effect in now["effects"]):
            return False
        for number, _, _, payload, status, _ in now["effects"]:
            if status == "review":
                self.store("decide", number, "done" if payload in now["receipts"] else "resend")
        return self.store("dispatch") != OPEN

    def fault(self, kind, when, detail):
        self.faults.append((kind, when, str(detail)))

    def compare(self, now, when):
        fault = lambda kind, detail: self.fault(kind, when, detail)  # noqa: E731

        def once(what, asked, found):
            """An acknowledged one is there once, an open one at most once, a refused one never."""
            for name, status in asked.items():
                count = found[name]
                if count > 1:
                    fault(f"{what} twice", name)
                elif status == ACKED and not count:
                    fault(f"{what} lost", name)
                elif status == REFUSED and count:
                    fault(f"{what} refused, yet done", name)

        log = [entry.split(":")[0] for entry in now["log"]]
        once("input", self.inputs, Counter(log))
        paid = {key: [entry.split(":")[0] for entry in log] for key, log in now["keys"].items()}
        once("payment", {n: s for n, (_, s) in self.pays.items()},
             Counter(n for names in paid.values() for n in names))

        # Effects: one for each payment, and a receipt for each that was sent.
        receipts = Counter(now["receipts"])
        journal = Counter(payload for _, _, _, payload, _, _ in now["effects"])
        if journal != Counter(n for names in paid.values() for n in names):
            fault("payments and effects differ", "")
        for _, key, _, name, status, _ in now["effects"]:
            allowed = {"done": (1,), "review": (0, 1)}.get(status, (0,))
            if receipts[name] > 1:
                fault("receipt twice", name)
            elif receipts[name] not in allowed:
                fault("receipt and journal differ", f"{name} is {status} with {receipts[name]}")
        for key, names in paid.items():
            if [n for n in now["receipts"] if n in names] != [n for n in names if receipts[n]]:
                fault("receipts out of order", key)

        # The history of versions, the journal of steps and the sources of each version.
        history = now["history"]
        steps = [step for step in now["steps"] if step != "migrate"]
        if steps != log:
            fault("journal lacks steps", f"{len(log)} inputs, {len(steps)} steps")
        if not isinstance(now["replayed"], int):
            fault("journal does not replay", now["replayed"])
        if Counter(e["event"] for e in history)["applied"] != len(log):
            fault("history and inputs differ", "")
        started = Counter(e["source"] for e in history if e["event"] == "activated")
        for source, count in started.items():
            if count > 1:
                fault("version activated again", f"{count} times")
        if now["owner"] not in started:
            fault("saved source never activated", "")
        for number, whole in now["sources"].items():
            if not whole:
                fault("version without its source", number)

        # What the owner and the editors asked for.
        staged = {e["ticket"]: e["candidate"] for e in history if e["event"] == "staged"}
        undone = Counter(e["event"] for e in history)["undone"]
        for op in self.ops:
            if op[0] == "build" and op[1] == ACKED and op[2] not in staged:
                fault("build lost", op[2])
            if op[0] == "swap":
                once("swap", {staged.get(op[2]): op[1]}, started)
        undos = Counter(op[1] for op in self.ops if op[0] == "undo")
        if undone < undos[ACKED]:
            fault("undo lost", "")
        if undone > undos[ACKED] + undos[OPEN]:
            fault("undo refused, yet done" if undos[REFUSED] else "undo twice", "")

        # Text. The owner's save is never lost, and an editor's change is there whole or not.
        for path, numbers in now["files"].items():
            if numbers is None:
                fault("file cut short", path)
            elif numbers[0] != self.edits["owner"]:
                fault("save lost", f"{path} has {numbers[0]}, saved {self.edits['owner']}")
        if None not in now["files"].values():
            for at, name in enumerate(PEOPLE[1:], 1):
                found = {numbers[at] for numbers in now["files"].values()}
                if len(found) > 1:
                    fault("change kept by halves", f"{name} {sorted(found)}")
                elif min(found) < self.kept[name]:
                    fault("kept change lost", name)
                elif max(found) > max([n for what, status, who, n in self.keeps
                                       if who == name and status != REFUSED], default=0):
                    fault("keep refused, yet done", name)
        for name in self.tokens:
            if any(not n or n[PEOPLE.index(name)] != self.edits[name] for n in now["copies"][name].values()):
                fault("editor's copy lost", name)
        for what, count in (("switch", now["versions"]), ("rollback", now["versions"] - now["active"])):
            done = Counter(op[1] for op in self.ops if op[0] == what)
            if not done[ACKED] <= count <= done[ACKED] + done[OPEN]:
                fault(f"{what} lost or repeated", f"{count} of {dict(done)}")

    def finish(self):
        self.kill()
        shutil.rmtree(self.root, ignore_errors=True)


# One phase at a time.

def with_editor(run):
    run.input("i1")
    run.add("ada")
    run.edit("ada")
    return run.build("ada")


def doubtful(run):
    """An effect in review: queued by a version that was rolled back."""
    run.store("switch", "001")
    run.pay("alice", "p1")
    run.store("rollback")
    run.store("dispatch")


def save_and_settle(run):
    run.save()
    run.ask("settle")


def owner_saves(run):
    with_editor(run)
    save_and_settle(run)


def swapped(run):
    run.owner("swap", ticket=with_editor(run))


def two_payments(run):
    run.pay("alice", "p1")
    run.pay("bob", "p2")


def killed_sending(run):
    """Also save while the hosts are down, so that there is something to build."""
    owner_saves(run)
    two_payments(run)
    run.ask("die sending")
    run.save()


def killed_keeping(run):
    owner_saves(run)
    run.ask("arm", 1 + next(i for i, call in enumerate(run.keep_calls) if call.endswith(FILES[1])))
    run.keep("ada")


def all_save(run):
    run.save()
    run.edit("ada")


# name -> (what comes before, the phase itself, what others do at each of its calls)
PHASES = {
    "input": (lambda run: run.input("i1"), lambda run: run.input("i2")),
    "save": (lambda run: run.input("i1"), save_and_settle, Run.save),
    "add editor": (lambda run: run.input("i1"), lambda run: run.add("ada"), Run.save),
    "editor's build": (lambda run: (with_editor(run), run.edit("ada")), lambda run: run.build("ada"), all_save),
    "swap": (with_editor, lambda run: run.owner("swap", ticket=run.ops[-1][2])),
    "undo": (swapped, lambda run: run.owner("undo")),
    "keep": (owner_saves, lambda run: run.keep("ada"), all_save),
    "payment": (lambda run: run.pay("alice", "p1"), lambda run: run.pay("alice", "p2")),
    "dispatch": (two_payments, lambda run: run.store("dispatch")),
    "decide": (doubtful, lambda run: run.store("decide", 1, "resend")),
    "switch": (two_payments, lambda run: run.store("switch", "010")),
    "rollback": (lambda run: run.store("switch", "010"), lambda run: run.store("rollback")),
    # Starting is a phase too, here after a kill that left something to do.
    "start after a send": (killed_sending, None),
    "start after a keep": (killed_keeping, None),
}


def begin(work, before, **storage):
    run = Run(work, **storage)
    if not run.start():
        raise RuntimeError("the hosts do not start")
    status, problem = run.ask("settle")
    if status != ACKED:
        raise RuntimeError(f"the hosts do not settle: {problem}")
    run.store("switch", "000")
    before(run)
    return run


def point(work, name, kill):
    """Run one phase and kill it before its call number `kill`, or after its answer.

    With a negative number it is only stopped there, and others go on meanwhile.
    """
    before, phase, *others = PHASES[name]
    if name == "start after a keep":
        Run.keep_calls = Run.keep_calls or point(work, "keep", 0)[1]
    run = begin(work, before)
    if phase is None:
        run.kill()
        run.log.write_text("")
        died = not run.recover(name, kill)
    else:
        run.log.write_text("")
        run.ask("arm", kill)
        if kill < 0:
            died = run.stopped(lambda: phase(run), lambda: others[0](run))
        else:
            phase(run)
            died = run.ask("calls")[0] == OPEN
    calls = [line.split(" ", 1)[1] for line in run.log.read_text().splitlines()]
    run.kill()
    at = f"{'others save' if kill < 0 else 'killed'} at call {abs(kill)} ({calls[abs(kill) - 1]})" if died else ""
    where = f"{name}, {at or 'after its answer'}"
    run.recover(where)
    run.kill()
    run.recover(where + ", second start")
    run.finish()
    return died, calls, run.faults


def chosen(calls):
    """Every call, but only the first, middle and last of a row of writes to one file."""
    points, start = [], 0
    for at in range(1, len(calls) + 1):
        if at == len(calls) or calls[at] != calls[start]:
            points += sorted({start, (start + at - 1) // 2, at - 1})
            start = at
    return [p + 1 for p in points]


def sweep(work, options):
    faults = []
    with ThreadPoolExecutor(options.jobs) as pool:
        for name in options.phases or PHASES:
            _, calls, found = point(work, name, 0)
            points = chosen(calls)
            if len(PHASES[name]) > 2:
                points += [-point for point in points]
            results = list(pool.map(lambda kill: point(work, name, kill), points))
            reached = [kill for kill, (died, _, _) in zip(points, results) if died]
            faults += found + [fault for _, _, more in results for fault in more]
            saves = sum(kill < 0 for kill in reached)
            print(f"{name}: {len(calls)} calls, killed at {len(reached) - saves} and after the answer, "
                  + (f"others saved at {saves}, " if saves else "")
                  + f"{sum(bool(more) for _, _, more in results) + bool(found)} runs with faults", flush=True)
    return faults


# Everything at once.

def storm(work, options):
    rng = random.Random(options.seed)
    run = begin(work, lambda run: (run.input("i0"), run.add("ada"), run.add("bob")), slow=options.slow,
                stalled=options.stalled, every=options.every)
    go, over, flight = threading.Event(), threading.Event(), {}
    idle = threading.Condition()

    def person(name, *choices):
        """Do one thing after the other, never while the hosts are down."""
        own, count = random.Random(f"{options.seed} {name}"), 0
        while not over.is_set():
            with idle:
                if not go.is_set():
                    idle.wait(0.05)
                    continue
                flight[name] = what = own.choice(choices)
            count += 1
            try:
                what[1](f"{name}{count}")
            finally:
                with idle:
                    flight.pop(name)
                    idle.notify_all()
            time.sleep(own.uniform(0, options.pause))

    # A keep takes an editor's copy as it is, so half of an edit if it comes between its two files.
    saving = {name: threading.Lock() for name in PEOPLE[1:]}

    def of_editor(name):
        def work_on(_):
            with saving[name]:
                run.edit(name)
            run.build(name)
        return (f"{name}'s build", work_on)

    def keep(_):
        name = rng.choice(PEOPLE[1:])
        with saving[name]:
            run.keep(name)

    def swap(_):
        built = [op for op in run.ops if op[0] == "build" and op[1] == ACKED]
        tried = {op[2] for op in run.ops if op[0] == "swap"}
        if built and built[-1][2] not in tried:
            run.owner("swap", ticket=built[-1][2])

    def change(_):
        with_undo = rng.random() < 0.5
        run.store("rollback") if with_undo else run.store("switch", f"{rng.randrange(8):03b}")

    page = ("input", run.input)
    people = [("x", page), ("y", page), ("owner", ("save", lambda _: run.save())),
              ("chief", ("swap", swap), ("undo", lambda _: run.owner("undo")),
               ("keep", keep), ("swap", swap)),
              ("ada", of_editor("ada")), ("bob", of_editor("bob")),
              ("p", ("payment", lambda n: run.pay("alice", n))), ("q", ("payment", lambda n: run.pay("bob", n))),
              ("r", ("payment", lambda n: run.pay("alice", n))),
              ("sender", ("dispatch", lambda _: run.send())), ("admin", ("switch", change))]
    threads = [threading.Thread(target=person, args=entry, daemon=True) for entry in people]
    for thread in threads:
        thread.start()
    struck, early, run.replay = Counter(), 0, False
    for number in range(1, options.kills + 1):
        go.set()
        time.sleep(rng.uniform(0.05, options.longest))
        struck.update(what for what, _ in list(flight.values()))
        go.clear()  # Nobody starts something new while the host dies, which can take long.
        run.kill()
        with idle:
            while flight:
                idle.wait(1)
        while rng.random() < 0.3:  # Kill it again while it starts.
            early += not run.recover(f"kill {number}, again at start", rng.randrange(1, 60))
            run.kill()
        if not run.recover(f"kill {number}"):
            raise RuntimeError("the hosts do not start again")
        if number % 10 == 0:
            print(f"{number} kills, {len(run.inputs)} inputs, {len(run.pays)} payments, "
                  f"{len(run.faults)} faults", flush=True)
    over.set()
    run.kill()
    run.replay = True
    run.recover("the end")
    run.kill()
    run.recover("the end, second start")
    last = run.look()
    run.compare(last, "the end, all sent")
    answers = Counter((op[0], op[1]) for op in run.ops)
    answers.update(("input", s) for s in run.inputs.values())
    answers.update(("payment", s) for _, s in run.pays.values())
    if len(last["receipts"]) != sum(status == ACKED for _, status in run.pays.values()):
        run.fault("payments and receipts differ", "the end", len(last["receipts"]))
    print("in flight when killed:", dict(struck), "and while starting:", early)
    print("answers:", {f"{a} {b}": n for (a, b), n in sorted(answers.items())})
    run.finish()
    return run.faults


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("sweep", "storm"))
    parser.add_argument("--macos", type=Path, default=HERE.parent, help="test the hosts of another checkout")
    parser.add_argument("--phases", nargs="+", choices=PHASES)
    parser.add_argument("--jobs", type=int, default=2, help="phases killed at the same time")
    parser.add_argument("--kills", type=int, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--longest", type=float, default=3, help="most seconds between start and kill")
    parser.add_argument("--pause", type=float, default=0.2, help="most seconds between two acts of a person")
    parser.add_argument("--slow", type=int, default=0, help="a sync takes up to this many microseconds")
    parser.add_argument("--stalled", type=int, default=0, help="microseconds of a stalled sync")
    parser.add_argument("--every", type=int, default=0, help="one sync in this many stalls")
    options = parser.parse_args()
    Run.macos = options.macos.resolve()
    prefix = os.environ.get("RATTLE_PREFIX")
    if not prefix:
        parser.error("set RATTLE_PREFIX to a Rattle installation")
    work = Path(tempfile.mkdtemp(prefix="rattle-recovery-")).resolve()
    try:
        compile_all(prefix, work)
        faults = (sweep if options.mode == "sweep" else storm)(work, options)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    kinds = Counter(kind for kind, _, _ in faults)
    for kind, count in kinds.most_common():
        print(f"{count} x {kind}, first: {next(f'{w}: {d}' for k, w, d in faults if k == kind)}")
    print("no loss and no duplicate" if not faults else f"{len(faults)} faults")
    return bool(faults)


if __name__ == "__main__":
    sys.exit(main())
