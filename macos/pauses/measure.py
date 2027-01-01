#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""How long clicks wait while the program under them is swapped, undone or restarted.

  measure.py run --native PREFIX --rounds 5 --out RUNS.jsonl
  measure.py table RUNS.jsonl...

Clients click all the while, each as soon as its last click is answered. What is
compiled is orders.rt and orders.rt with SPLIT set, before the clock starts.
"""
import argparse
from collections import defaultdict
import http.client
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "keyed")]
import keyed  # noqa: E402
import live  # noqa: E402

TOKEN = "measure"
WAYS = ("no swap", "swap", "undo", "restart")
# Orders and the bytes of text that each has besides. 170 bytes make 20,000 orders 4 MiB.
SIZES = ((10, 0), (1000, 0), (20000, 0), (20000, 170))
MOVERS = 4
# Notes how late a process that does nothing wakes up, in ms: a stall of the machine itself.
IDLE = """
import os, select, time
late = 0
while not select.select([0], [], [], 0)[0]:
    began = time.perf_counter()
    time.sleep(0.002)
    late = max(late, time.perf_counter() - began - 0.002)
print(late * 1000)
"""


def build(folder, native):
    """Both versions, compiled as the live page does, or by rustc for a try without Rattle."""
    text = (HERE / "orders.rt").read_text()
    edited = text.replace("const SPLIT: bool = false", "const SPLIT: bool = true")
    assert edited != text
    programs = []
    for name, source in (("first", text), ("second", edited)):
        path, program = folder / f"{name}.rt", folder / name
        if native:
            path.write_text(source)
            command = [sys.executable, "-B", str(HERE.parent / "bootstrap/build.py"), native, str(path)]
        else:
            path.write_text(source.replace("#![dialect(Rust)]", "").replace("fn main()", "fn act()")
                            + "\nfn main() { std::process::exit(i32::from(act())); }\n")
            command = ["rustc", "--edition", "2021", "-O", str(path)]
        subprocess.run([*command, "-o", str(program)], check=True, timeout=1800)
        programs.append(program)
    return programs


def order(key, split, note):
    return [*(["First", f"Last{key}"] if split else [f"First Last{key}"]), 0, 0, 0, "n" * note]


def seed(kind, database, programs, size, note):
    """A database in which the last of these programs is active and every order has its shape."""
    orders = {str(key): order(key, len(programs) == 2, note) for key in range(size)}
    if kind == "page":
        database.touch(mode=0o600)
        with live.closing_transaction(database) as db:
            db.commit()
            live.setup(db)
            for program in programs:
                live.activate(db, "main", program.read_bytes(), live.encode(orders), "")
    else:
        store = keyed.Keyed(database)
        for program in programs:
            version = store.switch(program)
        with store.transaction() as db:
            db.executemany("INSERT INTO keys VALUES (?,?,?,0)",
                           [(key, version, live.encode(state)) for key, state in orders.items()])


def stored(kind, database):
    """Every order as it is on the disk, with the version that wrote it."""
    with live.closing_transaction(database) as db:
        if kind == "keyed":
            return {key: (version, json.loads(state))
                    for key, version, state in db.execute("SELECT key,version,state FROM keys")}
        version, state = db.execute("SELECT id,state FROM versions ORDER BY id DESC LIMIT 1").fetchone()
        return {key: (version, value) for key, value in json.loads(state).items()}


class Host:
    def __init__(self, kind, database, port=0, program=None):
        self.kind, self.database = kind, database
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(HERE / "host.py"), kind, str(database), str(port), TOKEN,
             *([str(program)] if program else [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.port = self.answer()

    def answer(self):
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError(f"the host ended with status {self.process.wait()}")
        return json.loads(line)

    def ask(self, *command):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()
        return self.answer()

    def stop(self):
        self.process.communicate(json.dumps(["stop"]) + "\n", timeout=120)

    def restart(self, program):
        self.stop()
        return Host(self.kind, self.database, self.port, program)

    def send(self, key, action):
        """One request. While nobody listens it is tried again, as nothing took it."""
        if self.kind == "page":
            path, body = "/api/action", {"action": action}
        else:
            path, body = "/", {"key": key, "action": action}
        headers = {"X-Rattle-Token": TOKEN, "Origin": f"http://127.0.0.1:{self.port}"}
        while True:
            link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
            try:
                link.connect()
            except OSError:  # Refused, or on a Mac "invalid argument" if it was reset at once.
                time.sleep(0.001)
                continue
            try:
                link.request("POST", path, json.dumps(body), headers)
                reply = link.getresponse()
                data = json.loads(reply.read())
                break
            except ConnectionError:  # Also RemoteDisconnected: the host answers all that it took.
                time.sleep(0.001)
            finally:
                link.close()
        if reply.status != 200:
            raise ValueError(data.get("error", data))
        return data["version"]


class Clicks:
    """Clients that click on order after order until they are told to stop."""

    def __init__(self, host, size, clients):
        self.host, self.size, self.done, self.failed = host, size, [], []
        self.number, self.guard, self.over = 0, threading.Lock(), threading.Event()
        self.clients = [threading.Thread(target=self.click, daemon=True) for _ in range(clients)]
        for client in self.clients:
            client.start()

    def click(self):
        while not self.over.is_set():
            with self.guard:
                number, self.number = self.number, self.number + 1
            key = str(number * 7919 % self.size)
            began = time.perf_counter()
            try:
                version = self.host.send(key, f"add_{key}_{number % 3}")
            except (OSError, ValueError, http.client.HTTPException) as error:
                self.failed.append(str(error))
                return
            self.done.append((began, time.perf_counter(), version))
            time.sleep(0.001)

    def check(self):
        if self.failed:
            raise ValueError(self.failed[0])

    def finish(self):
        self.over.set()
        for client in self.clients:
            client.join(300)
        self.check()


def move(host, size):
    """Bring every order to the active version with an action that changes nothing."""
    keys, failed = iter(range(size)), []

    def mover():
        try:
            for key in keys:
                host.send(str(key), "look")
        except (OSError, ValueError, http.client.HTTPException) as error:
            failed.append(error)

    movers = [threading.Thread(target=mover) for _ in range(MOVERS)]
    for thread in movers:
        thread.start()
    for thread in movers:
        thread.join()
    if failed:
        raise failed[0]


def verify(orders, size, note, clicks):
    """No click is lost or repeated, and every order has the shape of the version that wrote it."""
    if set(orders) != {str(key) for key in range(size)}:
        raise ValueError("an order is missing or new")
    counted = 0
    for key, (version, state) in orders.items():
        blank = order(key, version != 1, note)  # The first program is version 1 in either store.
        if [*state[:-4], 0, 0, 0, state[-1]] != blank:
            raise ValueError(f"order {key} of version {version} is {state}")
        counted += sum(state[-4:-1])
    if counted != clicks:
        raise ValueError(f"{clicks} clicks were answered and {counted} are stored")


def run(kind, way, programs, size, note, clients, seconds):
    """One run in a new database. The window begins with the change and lasts `seconds`."""
    first, second = programs
    with tempfile.TemporaryDirectory(prefix="rattle-pauses-") as folder:
        database = Path(folder) / "orders.sqlite"
        seed(kind, database, programs if way == "undo" else [first], size, note)
        idle = subprocess.Popen([sys.executable, "-c", IDLE], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, text=True)
        host = Host(kind, database)
        clicks = Clicks(host, size, clients)
        try:
            started = time.perf_counter()
            while time.perf_counter() < started + 0.5 or len(clicks.done) < 2 * clients:
                clicks.check()
                time.sleep(0.01)
            before = database.stat().st_size, len(clicks.done)
            began = time.perf_counter()
            if way in ("swap", "swap and move"):
                host.ask("swap", str(second))
            elif way == "undo":
                host.ask("undo")
            elif way == "restart":
                host = clicks.host = host.restart(second)
            if way == "swap and move":
                move(host, size)
            whole = time.perf_counter() - began
            if way == "swap and move":
                seconds = whole
            time.sleep(max(0, began + seconds - time.perf_counter()))
            ended = time.perf_counter()
            clicks.finish()
            late = float(idle.communicate("\n")[0])
            grown = (database.stat().st_size - before[0]) / (len(clicks.done) - before[1])
        finally:
            clicks.over.set()
            host.stop()
            idle.kill()
            idle.wait()
        orders = stored(kind, database)
        verify(orders, size, note, len(clicks.done))
        newest = max(clicks.done, key=lambda click: click[1])[2]
    waits = [end - start for start, end, _ in clicks.done if end > began and start < ended]
    return {
        "store": kind, "way": way, "orders": size, "note": note, "clients": clients,
        "window": ended - began, "whole": None if way == "no swap" else whole, "longest": max(waits),
        "median": statistics.median(waits), "clicks": sum(began < end <= ended for _, end, _ in clicks.done),
        "moved": sum(version == newest for version, _ in orders.values()),
        "idle_ms": late, "bytes_per_click": grown}


def plan(rounds, sizes, clients):
    """Every combination once a round, in an order of its own."""
    shuffle = random.Random(49).shuffle
    for _ in range(rounds):
        # The page keeps one state for the whole program and refuses more than 1 MiB.
        combinations = [(kind, way, *size, count) for kind in ("page", "keyed") for way in WAYS
                        for size in sizes for count in clients if kind == "keyed" or not size[1]]
        shuffle(combinations)
        yield from combinations


def measure(args):
    sizes = [size for size in SIZES if size[0] <= args.largest]
    with tempfile.TemporaryDirectory(prefix="rattle-pauses-") as folder, open(args.out, "a") as out:
        programs = build(Path(folder), args.native)
        work = list(plan(args.rounds, sizes, args.clients))
        work += [("keyed", "swap and move", *size, 1) for size in sizes] * args.moves
        machine = {"system": platform.platform(), "cores": os.cpu_count(), "python": platform.python_version(),
                   "compiler": "Rattle" if args.native else "rustc",
                   "program_bytes": programs[0].stat().st_size}
        for number, (kind, way, size, note, clients) in enumerate(work, 1):
            while (load := os.getloadavg()[0]) > args.quiet:
                time.sleep(1)
            result = run(kind, way, programs, size, note, clients, args.seconds)
            result["load"] = load
            print(json.dumps(dict(result, **machine)), file=out, flush=True)
            print(f"{number}/{len(work)}", json.dumps(result), flush=True)


def spread(values, scale=1, digits=0):
    """The median, and the least and most if there is more than one."""
    low, middle, high = (f"{scale * f(values):,.{digits}f}" for f in (min, statistics.median, max))
    return middle if len(values) == 1 else f"{middle} ({low} to {high})"


def table(args):
    groups = defaultdict(list)
    for path in args.runs:
        for line in Path(path).read_text().splitlines():
            row = json.loads(line)
            groups[row["clients"], row["store"], row["orders"], row["note"], row["way"]].append(row)
    ways = (*WAYS, "swap and move")
    print("| Store | Clients | Orders | Way | Runs | Whole, ms | Longest wait, ms | Median wait, ms | Clicks |")
    print("|---|---:|---:|---|---:|---:|---:|---:|---:|")
    for key in sorted(groups, key=lambda k: (k[1] != "page", k[0], k[2], k[3], ways.index(k[4]))):
        clients, kind, orders, note, way = key
        rows = groups[key]

        def cell(name, *form):
            return spread([row[name] for row in rows], *form)

        print(f"| {kind} | {clients} | {orders:,}{' (4 MiB)' if note else ''} | {way} | {len(rows)} | "
              f"{'' if way == 'no swap' else cell('whole', 1000)} | {cell('longest', 1000)} | "
              f"{cell('median', 1000, 1)} | {cell('clicks')} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)
    runs = sub.add_parser("run", help="measure and add one JSON line for each run to a file")
    runs.add_argument("--native", help="Rattle prefix with bin/rattle-bootstrap. Without it rustc compiles")
    runs.add_argument("--rounds", type=int, default=5)
    runs.add_argument("--moves", type=int, default=1, help="runs that also move every order after the swap")
    runs.add_argument("--seconds", type=float, default=10, help="how long the clicks are watched")
    runs.add_argument("--quiet", type=float, default=4,
                      help="the most load over the last minute that a run may start with (default 4)")
    runs.add_argument("--clients", type=int, nargs="+", default=[1, 4])
    runs.add_argument("--largest", type=int, default=20000, help="leave out sizes with more orders")
    runs.add_argument("--out", type=Path, required=True)
    sub.add_parser("table", help="print what such files hold").add_argument("runs", nargs="+")
    args = parser.parse_args()
    (measure if args.mode == "run" else table)(args)


if __name__ == "__main__":
    main()
