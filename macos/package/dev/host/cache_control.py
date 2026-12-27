#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check per-crate proof reuse with the installed compiler and an empty test prelude."""
import argparse
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

# The graph: caller uses helper, sibling uses neither, app uses caller and sibling.
CRATES = ("core", "helper", "caller", "sibling")


class Project:
    def attach(self, prefix, work):
        """Use the installed driver on a project directory."""
        sys.path[:0] = [str(prefix / "share/rattle/macos"), str(prefix / "share/rattle/host")]
        import build
        import proof
        import proof_cache
        self.build, self.proof, self.notes = build, proof, proof_cache
        self.share, self.work = prefix / "share/rattle", work
        self.cache = work / "cache"

    def __init__(self, prefix, work):
        self.attach(prefix, work)
        for folder in (self.cache, self.cache / "v1"):
            folder.mkdir(mode=0o700)
        (work / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
        (work / "helper.rt").write_text("pub mod result;\n")
        self.body("result ≡ result")
        (work / "caller.rt").write_text("pub fn choice() -> u8 { helper::result::choice() }\n")
        (work / "sibling.rt").write_text(
            "pub fn pass(value: u8) -> u8 ensures { result ≡ value } { value }\n")
        (work / "app.rt").write_text("fn main() -> u8 { sibling::pass(caller::choice()) }\n")
        (work / "app.crates").write_text("helper helper.rt\ncaller caller.rt helper\n"
                                         "sibling sibling.rt\napp app.rt caller sibling\n")

    def body(self, promise):
        (self.work / "result.rt").write_text(
            f"pub fn choice() -> u8 ensures {{ {promise} }} {{ 0 }}\n")

    def verify(self, cache):
        """One check in a fresh directory. Returns the MIR and what the compiler ran."""
        crates = self.build.roots(self.work / "app.crates")
        crates[0] = ("core", self.work / "core.rt", ())
        notes = []
        with tempfile.TemporaryDirectory(dir=self.work) as tmp, \
                patch.object(subprocess, "run", wraps=subprocess.run) as commands, \
                patch.object(self.notes, "note", lambda *words: notes.append(words)):
            mir = self.proof.verify(self.build.COMPILER, self.share, crates, Path(tmp),
                                    fixture=True, cache=cache)
        ran = Counter((call.args[0][3], call.args[0][1]) for call in commands.call_args_list
                      if call.args[0][1] != "logic")
        return mir, ran, notes

    def expect(self, label, rebuilt, rejected=()):
        start = time.monotonic()
        mir, ran, notes = self.verify(self.cache / "v1")
        expected = Counter((crate, step) for crate in rebuilt
                           for step in ("interface", "contracts", "theorem", "typing"))
        # The program's own theorem and the verdict are never taken from the cache.
        expected.update([("app", "theorem"), ("app", "verdict")])
        if ran != expected:
            raise ValueError(f"{label}: missing {expected - ran}, unexpected {ran - expected}")
        refused = {name: why for event, name, *why in notes if event == "rejected"}
        if set(rejected) - set(refused):
            raise ValueError(f"{label}: expected a rejected record for {rejected}, got {notes}")
        if mir != self.verify(None)[0]:
            raise ValueError(f"{label}: the MIR differs from that of a check without a cache")
        reused = [name for name in CRATES if name not in rebuilt]
        print(f"PASS {label}: rebuilt {', '.join(rebuilt) or 'none'}; "
              f"reused {', '.join(reused) or 'none'}; same MIR as without a cache"
              + "".join(f"; refused {name} ({refused[name][0]})" for name in rejected)
              + f"; {time.monotonic() - start:.0f} s", flush=True)


def check(prefix):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        project = Project(prefix, work)
        project.expect("cold", CRATES)
        project.expect("warm", ())
        old, = [path.parent for path in project.cache.glob("v1/*/helper.theorem")]
        shutil.copytree(old, work / "old-helper")

        project.body("result ≡ 0")
        project.expect("changed postcondition", ("helper", "caller"), ("helper",))

        shutil.rmtree(old)
        shutil.copytree(work / "old-helper", old)
        old.chmod(0o700)
        project.expect("stale record put back", ("helper",), ("helper",))

        proof, = project.cache.glob("v1/*/sibling.theorem")
        data = bytearray(proof.read_bytes())
        data[len(data) // 2] ^= 1
        proof.write_bytes(data)
        project.expect("corrupt record", ("sibling",), ("sibling",))

        project.body("result ≡ 1")
        try:
            project.verify(project.cache / "v1")
        except subprocess.CalledProcessError as error:
            print(f"PASS false postcondition with a full cache: refused at {error.cmd[3]} "
                  f"{error.cmd[1]}", flush=True)
        else:
            raise ValueError("a false postcondition was accepted")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    check(parser.parse_args().prefix.resolve(strict=True))
