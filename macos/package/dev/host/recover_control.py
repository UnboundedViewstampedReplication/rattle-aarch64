#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that proofs of one job are found again by jobs that split it and rename it.

A job proves some library crates and those below them, without a verdict. Each job starts with an
empty work folder, so all that it does not prove it has to fetch from the store of records."""
import argparse
import contextlib
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile

from cache_control import Project

# caller uses helper, helper uses core, sibling uses neither but core.
WHOLE, LEFT, RIGHT = ("core", "helper", "caller", "sibling"), ("core", "helper", "caller"), ("core", "sibling")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def job(project, run, members):
    """Proves the crates of one job. Returns whether it passed, what it proved, and what it
    fetched with the run that proved it."""
    crates = [c for c in project.build.roots(project.work / "app.crates") if c[0] in members]
    crates[0] = ("core", project.work / "core.rt", ())
    notes, proved = [], set()
    real = subprocess.run

    def command(words, **options):
        if words[1] != "logic":
            proved.add(words[3])
        return real(words, **options)

    with tempfile.TemporaryDirectory(dir=project.work) as tmp:
        require(not any(Path(tmp).iterdir()), "the work folder is not empty")
        os.environ["RATTLE_PROOF_RUN"] = run
        subprocess.run = command
        keep, project.notes.note = project.notes.note, lambda *words: notes.append(words)
        try:
            project.proof.verify(project.build.COMPILER, project.share, crates, Path(tmp),
                                 fixture=True, library=True, cache=project.cache / "v1")
            passed = True
        except subprocess.CalledProcessError:
            passed = False
        finally:
            subprocess.run, project.notes.note = real, keep
    fetched = {words[1]: words[2].removeprefix("proved by ") for words in notes if words[0] == "hit"}
    return passed, proved, fetched


def stored(project):
    """Every file of the store, with its digest."""
    return {str(p.relative_to(project.cache)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in project.cache.rglob("*") if p.is_file() and p.name != ".lock"}


def expect(project, label, run, members, proved, origins):
    passed, did, fetched = job(project, run, members)
    require(passed, f"{label}: {run} failed")
    require(did == set(proved), f"{label}: {run} proved {sorted(did)}, not {sorted(proved)}")
    wanted = {name: origins[name] for name in members if name not in proved}
    require(fetched == wanted, f"{label}: {run} fetched {fetched}, not {wanted}")
    credit = ", ".join(f"{name} by {by}" for name, by in sorted(fetched.items()))
    print(f"PASS {label}: {run} reused {len(fetched)} of {len(members)} crates"
          f" ({credit or 'none'}); proved {', '.join(sorted(proved)) or 'none'}", flush=True)


def stored_file(project, crate, suffix):
    found, = project.cache.glob(f"v1/*/{crate}.{suffix}")
    return found


def sibling(project, body):
    (project.work / "sibling.rt").write_text(
        f"pub fn pass(value: u8) -> u8 ensures {{ result ≡ value }} {{ {body} }}\n")


def check(prefix):
    with tempfile.TemporaryDirectory() as tmp:
        project = Project(prefix, Path(tmp).resolve())
        first = dict.fromkeys(WHOLE, "whole")
        expect(project, "one job", "whole", WHOLE, WHOLE, {})
        expect(project, "split and renamed", "left", LEFT, (), first)
        expect(project, "split and renamed", "right", RIGHT, (), first)

        stored_file(project, "sibling", "typing").rename(project.work / "moved-away")
        expect(project, "missing file", "right-2", RIGHT, ("sibling",), first)
        expect(project, "missing file", "left-2", LEFT, (), first)
        now = first | {"sibling": "right-2"}

        proof = stored_file(project, "helper", "theorem")
        data = bytearray(proof.read_bytes())
        data[len(data) // 2] ^= 1
        proof.write_bytes(data)
        expect(project, "bad checksum", "left-3", LEFT, ("helper",), now)
        expect(project, "bad checksum", "right-3", RIGHT, (), now)
        now |= {"helper": "left-3"}

        project.body("result ≡ 0")
        expect(project, "changed input", "left-4", LEFT, ("helper", "caller"), now)
        expect(project, "changed input", "right-4", RIGHT, (), now)
        now |= {"helper": "left-4", "caller": "left-4"}

        sibling(project, "0")
        before = stored(project)
        passed, did, _ = job(project, "right-5", RIGHT)
        require(not passed and did == {"sibling"}, f"failed job: passed={passed}, proved {did}")
        require(stored(project) == before, "a failed job changed the store")
        print("PASS failed job: right-5 was refused at sibling and stored nothing", flush=True)
        expect(project, "failed job", "left-5", LEFT, (), now)
        sibling(project, "let kept = value; kept")
        expect(project, "failed job", "right-6", RIGHT, ("sibling",), now)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    check(parser.parse_args().prefix.resolve(strict=True))
