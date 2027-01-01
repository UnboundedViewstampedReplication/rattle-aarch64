#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that two processes keep each other out of a locked file, on macOS or Linux."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import selectors
import subprocess
import sys
import tempfile
import time

import peer

PEER = [sys.executable, "-IB", str(Path(peer.__file__).resolve())]
ROUNDS = 1000
TRIES = 20             # at a race in which the processes meet, or lose an update without a lock
WAIT, STILL = 60, 0.3  # seconds for an answer, and to see that none comes
NOT_FOUND, EXISTS, NOT_A_DIRECTORY, IS_A_LINK = (f"error {n}" for n in (2, 17, 20, 40))


class NeverMet(ValueError):
    """One process ended its race before the other began, so the race shows nothing."""


class Process:
    """One running program that obeys the commands of guest.rs."""
    def __init__(self, name, command, folder):
        self.name = name
        self.count = 0
        self.rest = b""
        self.child = subprocess.Popen(command, cwd=folder, bufsize=0, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.ready = selectors.DefaultSelector()
        self.ready.register(self.child.stdout, selectors.EVENT_READ)

    def send(self, command):
        self.asked = command
        try:
            self.child.stdin.write(command.encode() + b"\n")
        except BrokenPipeError:
            pass  # It has ended already. reply() says so, with what it wrote.

    def reply(self, seconds=WAIT):
        """The next line, or None if there is none in time."""
        end = time.monotonic() + seconds
        while b"\n" not in self.rest:
            if not self.ready.select(max(0, end - time.monotonic())):
                return None
            data = os.read(self.child.stdout.fileno(), 1 << 16)
            if not data:
                raise ValueError(f"{self.name} ended at {self.asked!r}: {self.child.stderr.read()[:500]!r}")
            self.rest += data
        line, self.rest = self.rest.split(b"\n", 1)
        return line.decode()

    def ask(self, command):
        self.send(command)
        found = self.reply()
        if found is None:
            raise ValueError(f"{self.name} gave no answer to {command!r}")
        return found

    def expect(self, command, *wanted):
        found = self.ask(command)
        if found not in (wanted or ("ok",)):
            raise ValueError(f"{self.name} answered {found!r} to {command!r}, not {' or '.join(wanted or ['ok'])}")
        self.count += 1
        return found

    def waits(self, command):
        """The command has no answer yet."""
        self.send(command)
        found = self.reply(STILL)
        if found is not None:
            raise ValueError(f"{self.name} answered {found!r} to {command!r} instead of waiting")

    def resumes(self):
        found = self.reply()
        if found != "ok":
            raise ValueError(f"{self.name} answered {found!r} after waiting for {self.asked!r}")
        self.count += 1

    def finish(self):
        self.child.stdin.close()
        status, problem = self.child.wait(WAIT), self.child.stderr.read()
        if status or problem or self.child.stdout.read():
            raise ValueError(f"{self.name} ended with status {status} and {problem[:500]!r}")

    def kill(self):
        self.child.kill()
        self.child.wait(WAIT)

    def close(self):
        if self.child.poll() is None:
            self.kill()
        self.ready.close()
        for stream in (self.child.stdin, self.child.stdout, self.child.stderr):
            stream.close()


def contents(folder):
    """What this process sees in the folder."""
    found = {}
    for path in folder.rglob("*"):
        name = str(path.relative_to(folder))
        if path.is_symlink():
            found[name] = "-> " + os.readlink(path)
        elif path.is_file():
            found[name] = path.read_text()
    return found


def contention(start, folder):
    """An exclusive lock keeps out every other opened file, and a shared one the exclusive ones."""
    a, b = start(0), start(1)
    a.expect("open 0 rwc file")
    a.expect("open 1 r file")
    b.expect("open 0 rw file")
    if a.ask("id 0") != b.ask("id 0"):
        raise ValueError("the processes opened different files")
    a.expect("try 0")
    a.expect("try 0")
    a.expect("try 1", "busy")
    b.expect("try 0", "busy")
    b.expect("try-share 0", "busy")
    a.expect("write 0 first")
    b.expect("read 0", "ok first")  # a lock keeps out only those who lock
    a.expect("unlock 0")
    b.expect("try 0")
    a.expect("try 0", "busy")
    a.expect("try-share 1", "busy")
    b.expect("write 0 second")
    b.expect("unlock 0")

    a.expect("try-share 0")
    b.expect("try-share 0")
    a.expect("try 1", "busy")
    a.expect("unlock 0")
    a.expect("try 1", "busy")
    b.expect("unlock 0")
    a.expect("try 1")  # opened only to read
    b.expect("try-share 0", "busy")
    a.expect("unlock 1")
    b.expect("try-share 0")
    return {"file": "second"}


def waiting(start, folder):
    """A call without the nonblocking flag waits for the lock."""
    a, b = start(0), start(1)
    a.expect("open 0 rwc file")
    b.expect("open 0 rw file")
    a.expect("lock 0")
    b.waits("lock 0")
    a.expect("write 0 first")
    a.expect("unlock 0")
    b.resumes()
    a.expect("try 0", "busy")
    b.expect("read 0", "ok first")
    a.waits("share 0")
    b.expect("write 0 second")
    b.expect("unlock 0")
    a.resumes()
    b.expect("try-share 0")
    b.expect("unlock 0")
    b.waits("lock 0")
    a.expect("unlock 0")
    b.resumes()
    return {"file": "second"}


def release(start, folder):
    """Closing the file ends the lock, and so does the end of the process."""
    a, b = start(0), start(1)
    a.expect("open 0 rwc file")
    b.expect("open 0 rw file")
    a.expect("try 0")
    b.expect("try 0", "busy")
    a.expect("close 0")
    b.expect("try 0")
    b.expect("unlock 0")
    for end in Process.finish, Process.kill:
        a = start(0)
        a.expect("open 0 rw file")
        a.expect("try 0")
        b.expect("try 0", "busy")
        end(a)
        b.expect("try 0")
        b.expect("unlock 0")
    b.expect("write 0 last")
    return {"file": "last"}


def renaming(start, folder):
    """A lock belongs to the file and not to its name."""
    a, b = start(0), start(1)
    a.expect("open 0 rwx old")
    b.expect("open 0 rw old")
    first = a.ask("id 0")
    a.expect("try 0")
    a.expect("write 0 one")
    b.expect("try 0", "busy")
    a.expect("rename old new")
    b.expect("try 0", "busy")
    b.expect("open 1 rw old", NOT_FOUND)
    b.expect("open 1 rw new")
    b.expect("id 1", first)
    b.expect("try 1", "busy")

    # Another file takes the old name.
    b.expect("open 2 rwx old")
    if b.ask("id 2") == first:
        raise ValueError("the new file is the old one")
    b.expect("try 2")
    b.expect("write 2 other")
    a.expect("write 0 two")
    b.expect("read 1", "ok two")

    # It replaces the locked file, whose lock and contents last while it is open.
    b.expect("rename old new")
    b.expect("try 0", "busy")
    a.expect("open 1 rw new")
    a.expect("id 1", b.ask("id 2"))
    a.expect("try 1", "busy")
    a.expect("read 0", "ok two")
    a.expect("unlock 0")
    b.expect("try 0")
    b.expect("unlock 2")
    a.expect("try 1")
    a.expect("write 1 three")
    b.expect("read 2", "ok three")
    b.expect("read 0", "ok two")
    b.expect("rename missing new", NOT_FOUND)
    return {"new": "three"}


def links(start, folder):
    """O_NOFOLLOW refuses a link as the last part of a path, and changes nothing."""
    (folder / "inside").mkdir()
    (folder / "target").write_text("kept")
    (folder / "inside/file").write_text("within")
    for name, to in ("link", "target"), ("dangling", "missing"), ("folder", "inside"):
        (folder / name).symlink_to(to)
    a, b = start(0), start(1)
    for it in a, b:
        for how in "rn", "rwn", "wtn", "rwcn":
            it.expect(f"open 0 {how} link", IS_A_LINK)
        it.expect("open 0 rn dangling", IS_A_LINK)
        it.expect("open 0 rwcn dangling", IS_A_LINK)
        it.expect("open 0 rn folder", IS_A_LINK)
        it.expect("open 0 rnd folder", NOT_A_DIRECTORY, IS_A_LINK)  # std::fs::remove_dir_all takes either
        it.expect("open 0 rwx link", EXISTS)
        it.expect("open 0 rwx dangling", EXISTS)
        it.expect("open 0 r dangling", NOT_FOUND)
        it.expect("open 0 rnd inside")
        it.expect("open 0 rn folder/file")
        it.expect("read 0", "ok within")
    # Following the link reaches the same file, and so the same lock.
    a.expect("open 0 rwn target")
    b.expect("open 0 rw link")
    b.expect("id 0", a.ask("id 0"))
    a.expect("try 0")
    b.expect("try 0", "busy")
    b.expect("open 1 rn link", IS_A_LINK)
    a.expect("unlock 0")
    b.expect("try 0")
    return {"target": "kept", "inside/file": "within", "link": "-> target", "dangling": "-> missing",
            "folder": "-> inside"}


def race(start, folder, locking, update):
    """Both add to one record at once. Gives the last record and how often a lock was taken."""
    (folder / "lock").touch()
    (folder / "state").write_bytes(peer.record(0))
    both = start(0), start(1)
    for it in both:
        it.expect("open 0 rw " + ("lock" if update == "replace" else "state"))
    for n, it in enumerate(both):
        it.send(f"race 0 {ROUNDS} {locking} {update} draft{n}")
    replies, seen, end = [None, None], 0, time.monotonic() + 10 * WAIT
    while None in replies:
        if time.monotonic() > end:
            raise ValueError("the race has no end")
        if update == "replace":
            now = peer.number((folder / "state").read_bytes())  # never a part of one
            if now < seen and locking != "none":
                raise ValueError("an update was undone")
            seen = now
        replies = [reply or it.reply(0.001) for reply, it in zip(replies, both)]
    if not all(reply.startswith("ok ") for reply in replies):
        raise ValueError(f"the race ended with {replies}")
    return peer.number((folder / "state").read_bytes()), sum(int(reply[3:]) for reply in replies)


def updates(locking, update):
    def scenario(start, folder):
        last, busy = race(start, folder, locking, update)
        if last != 2 * ROUNDS:
            raise ValueError(f"{2 * ROUNDS - last} of {2 * ROUNDS} updates were lost")
        if locking == "try" and not busy:
            raise NeverMet("the processes never met")
        return {"lock": "", "state": peer.record(2 * ROUNDS).decode()}
    scenario.__name__ = f"{update} under {locking}"
    return scenario


SCENARIOS = [contention, waiting, release, renaming, links,
             *(updates(locking, update) for locking in ("wait", "try") for update in ("replace", "place"))]


class Pair:
    """Runs scenarios with two programs, each in a new folder."""
    def __init__(self, left, right, folder):
        self.commands = left, right
        self.folder = folder
        self.count = 0

    def run(self, scenario):
        for _ in range(TRIES - 1):
            try:
                return self.attempt(scenario)
            except NeverMet:
                pass
        return self.attempt(scenario)

    def attempt(self, scenario):
        started = []
        with tempfile.TemporaryDirectory(dir=self.folder) as made:
            folder = Path(made)

            def start(n):
                started.append(Process(f"process {'AB'[n]}", self.commands[n], folder))
                return started[-1]
            try:
                wanted = scenario(start, folder)
                for it in started:
                    if it.child.poll() is None:
                        it.finish()
                    self.count += it.count
                if isinstance(wanted, dict) and contents(folder) != wanted:
                    raise ValueError(f"the folder holds {str(contents(folder))[:500]}")
                return wanted
            except (ValueError, OSError) as error:
                kind = NeverMet if isinstance(error, NeverMet) else ValueError
                raise kind(f"{scenario.__name__}: {error}") from error
            finally:
                for it in started:
                    it.close()


def without_lock(start, folder):
    """The control: the same race loses updates."""
    return 2 * ROUNDS - race(start, folder, "none", "replace")[0]


def failed_upgrade(start, folder):
    """What is left of a shared lock after an attempt to make it exclusive fails. flock promises neither."""
    a, b = start(0), start(1)
    for it in a, b:
        it.expect("open 0 rwc file")
        it.expect("try-share 0")
    a.expect("try 0", "busy")
    b.expect("unlock 0")
    return "kept" if b.ask("try 0") == "busy" else "lost"


def check(program, folder):
    """Two processes of the program, and one of it beside the host's own calls in each order."""
    counts = {}
    for name, left, right in (("two compiled", program, program), ("compiled and host", program, PEER),
                              ("host and compiled", PEER, program)):
        pair = Pair(left, right, folder)
        for scenario in SCENARIOS:
            pair.run(scenario)
        counts[name] = pair.count
        if left == right and not any(pair.run(without_lock) for _ in range(TRIES)):
            raise ValueError("no race lost an update without a lock, so the races show nothing")
    return {"answers": counts, "shared_lock_after_failed_upgrade": Pair(program, program, folder).run(failed_upgrade)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("programs", type=Path, nargs="+", help="trusted builds of guest.rs for this host")
    parser.add_argument("--folder", type=Path, help="where to make the temporary files")
    args = parser.parse_args()
    report = {"system": platform.system(), "machine": platform.machine(),
              "release": platform.mac_ver()[0] or platform.release(), "rounds": ROUNDS, "programs": {}}
    try:
        for program in args.programs:
            program = program.resolve(strict=True)
            result = check([str(program)], args.folder)
            report["programs"][program.name] = {
                "sha256": hashlib.sha256(program.read_bytes()).hexdigest(), **result}
            print(f"{program.name}: passed", file=sys.stderr, flush=True)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"file locks: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
