#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""How long requests wait while the program is replaced, by size of the state.

  python3 -B macos/pause/measure.py PREFIX

Four clients send actions to one host over macos/live.py's state. Halfway
through, nothing happens, the next version is swapped in, the last swap is
undone, or the host is stopped and started again with the next version.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
MACOS = HERE.parent
sys.path.insert(0, str(MACOS))
import live  # noqa: E402

CLIENTS, ACTIONS = 4, 60
SIZES = (10, 20000)
MODES = ("steady", "swap", "undo", "restart")


def arguments(database, mode, **extra):
    values = dict(db=database, session="main", editor=None, mode=mode, timeout=300,
                  show_state=False, action=None, words=[])
    values.update(extra)
    return live.argparse.Namespace(**values)


def host(database):
    """Serve requests from stdin, one line each, several at a time."""
    out = threading.Lock()

    def serve(number, command, argument):
        try:
            if command == "add":
                result = live.operate(arguments(database, "send", action="add"))
            elif command == "load":
                result = live.install(arguments(database, "load"), Path(argument))
            else:
                result = live.operate(arguments(database, "undo"))
            answer = {"id": number, "digest": result["source"] if command == "add" else None}
        except live.ERRORS as error:
            answer = {"id": number, "error": str(error)}
        with out:
            print(json.dumps(answer), flush=True)

    for line in sys.stdin:
        threading.Thread(target=serve, args=json.loads(line)).start()


class Host:
    def __init__(self, database):
        self.process = subprocess.Popen([sys.executable, "-B", __file__, "host", str(database)],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.lock, self.waiting, self.number = threading.Lock(), {}, 0
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            answer = json.loads(line)
            with self.lock:
                event, box = self.waiting.pop(answer["id"])
            box.update(answer)
            event.set()

    def ask(self, command, argument=None):
        event, box = threading.Event(), {}
        with self.lock:
            self.number += 1
            self.waiting[self.number] = event, box
            self.process.stdin.write(json.dumps([self.number, command, argument]) + "\n")
            self.process.stdin.flush()
        if not event.wait(600):
            raise ValueError(f"no answer to {command}")
        if "error" in box:
            raise ValueError(box["error"])
        return box

    def stop(self):
        self.process.stdin.close()
        self.process.wait(60)
        self.process.stdout.close()


class Door:
    """Lets requests through, or holds them while the host is down."""

    def __init__(self, host):
        self.host, self.ready, self.open, self.inside = host, threading.Condition(), True, 0

    def add(self):
        with self.ready:
            self.ready.wait_for(lambda: self.open)
            self.inside += 1
            running = self.host
        try:
            return running.ask("add")
        finally:
            with self.ready:
                self.inside -= 1
                self.ready.notify_all()

    def restart(self, database, program):
        with self.ready:
            self.open = False
            self.ready.wait_for(lambda: not self.inside)
        self.host.stop()
        self.host = Host(database)
        self.host.ask("load", program)
        with self.ready:
            self.open = True
            self.ready.notify_all()


def measure(work, programs, size, mode, actions=ACTIONS):
    """One run. Every acknowledged add has to be in the final state."""
    database = work / f"{size}-{mode}-{time.monotonic_ns()}.sqlite"
    first, second = programs
    database.touch(mode=0o600)
    with live.closing(live.sqlite3.connect(str(database))) as db, db:
        live.setup(db)
        live.activate(db, "main", first.read_bytes(), json.dumps([0] * size, separators=(",", ":")),
                      "first")
    door = Door(Host(database))
    if mode == "undo":
        door.host.ask("load", str(second))
    waits, digests, failures = [], [], []
    halfway, left = threading.Event(), [actions]
    guard = threading.Lock()

    def client():
        while True:
            with guard:
                if not left[0]:
                    return
                left[0] -= 1
                if left[0] <= actions // 2:
                    halfway.set()
            start = time.monotonic()
            try:
                answer = door.add()
            except ValueError as error:
                failures.append(str(error))
                continue
            waits.append(time.monotonic() - start)
            digests.append(answer["digest"])

    start = time.monotonic()
    clients = [threading.Thread(target=client) for _ in range(CLIENTS)]
    for one in clients:
        one.start()
    halfway.wait()
    began = time.monotonic()
    if mode == "swap":
        door.host.ask("load", str(second))
    elif mode == "undo":
        door.host.ask("undo")
    elif mode == "restart":
        door.restart(database, str(second))
    change = time.monotonic() - began if mode != "steady" else 0.0
    for one in clients:
        one.join()
    total = time.monotonic() - start
    door.host.stop()
    state = live.operate(arguments(database, "status", show_state=True))["state"]
    second_digest = live.hashlib.sha256(second.read_bytes()).hexdigest()
    expected = sum(100 if d == second_digest else 1 for d in digests)
    if failures or len(digests) != actions or state[0] != expected or len(state) != size:
        raise ValueError(f"{size} {mode}: {len(digests)} of {actions} done, first counter {state[0]}, "
                         f"expected {expected}, {failures[:3]}")
    return {"size": size, "mode": mode, "completed": len(digests), "total_s": round(total, 2),
            "longest_wait_s": round(max(waits), 2),
            "median_wait_s": round(sorted(waits)[len(waits) // 2], 2), "change_s": round(change, 2),
            "by_new_version": digests.count(second_digest)}


def build(prefix, work, name, replace=()):
    text = (HERE / "before.rt").read_text()
    for old, new in replace:
        assert old in text
        text = text.replace(old, new)
    (work / f"{name}.rt").write_text(text)
    subprocess.run([sys.executable, "-B", str(MACOS / "bootstrap/build.py"), str(prefix),
                    str(work / f"{name}.rt"), "-o", str(work / name)],
                   check=True, stdout=sys.stderr, timeout=900)
    return work / name


NEXT = ("const STEP: u64 = 1;", "const STEP: u64 = 100;")
# The control: a migration that is known to take this long.
SLOW = ('    let mut next = String::from("[");', '    if action == "migrate" {\n'
        '        std::thread::sleep(std::time::Duration::from_secs(20));\n    }\n'
        '    let mut next = String::from("[");')


def main(prefix):
    work = Path(tempfile.mkdtemp(prefix="rattle-pause-"))
    try:
        first, second = build(prefix, work, "first"), build(prefix, work, "second", [NEXT])
        slow = build(prefix, work, "slow", [NEXT, SLOW])
        print(f"load before: {os.getloadavg()[0]:.0f} on {os.cpu_count()} processors")
        print("size    mode     done  total s  longest wait s  median s  change s  on new version")
        for size in SIZES:
            for mode in MODES:
                r = measure(work, (first, second), size, mode)
                print(f"{size:<7} {mode:<8} {r['completed']:<5} {r['total_s']:<8} {r['longest_wait_s']:<15} "
                      f"{r['median_wait_s']:<9} {r['change_s']:<9} {r['by_new_version']}", flush=True)
        planted = measure(work, (first, slow), SIZES[0], "swap")
        print(f"load after: {os.getloadavg()[0]:.0f}")
        if min(planted["longest_wait_s"], planted["change_s"]) < 20:
            raise ValueError(f"the control failed: a 20 s migration showed as {planted}")
        print(f"control: a migration made to sleep 20 s shows as a longest wait of {planted['longest_wait_s']} s")
    finally:
        shutil.rmtree(work, True)


if __name__ == "__main__":
    if sys.argv[1] == "host":
        host(Path(sys.argv[2]))
    else:
        main(Path(sys.argv[1]).resolve())
