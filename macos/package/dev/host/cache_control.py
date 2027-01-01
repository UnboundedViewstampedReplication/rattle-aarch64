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
        self.compiler = build.COMPILER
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

    def verify(self, cache, notes=None):
        """One check in a fresh directory. Returns the MIR and what the compiler ran. A check that is refused
        leaves what its records gave in `notes`."""
        crates = self.build.roots(self.work / "app.crates")
        crates[0] = ("core", self.work / "core.rt", ())
        notes = [] if notes is None else notes
        with tempfile.TemporaryDirectory(dir=self.work) as tmp, \
                patch.object(subprocess, "run", wraps=subprocess.run) as commands, \
                patch.object(self.notes, "note", lambda *words: notes.append(words)):
            mir = self.proof.verify(self.compiler, self.share, crates, Path(tmp),
                                    fixture=True, cache=cache)
        ran = Counter((call.args[0][3], call.args[0][1]) for call in commands.call_args_list
                      if call.args[0][1] != "logic")
        return mir, ran, notes

    def logic_was(self, label, *events):
        if self.logic != list(events):
            raise ValueError(f"{label}: the logic step's record gave {self.logic}, not {list(events)}")
        print(f"PASS {label}: logic record {', '.join(events)}", flush=True)

    def expect(self, label, rebuilt, rejected=()):
        start = time.monotonic()
        mir, ran, notes = self.verify(self.cache / "v1")
        self.logic = [event for event, name, *_ in notes if name == "logic"]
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
        project.logic_was("cold", "miss")
        project.expect("warm", ())
        project.logic_was("warm", "hit")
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

        moved(project, prefix)

        project.body("result ≡ 1")
        try:
            project.verify(project.cache / "v1")
        except subprocess.CalledProcessError as error:
            print(f"PASS false postcondition with a full cache: refused at {error.cmd[3]} "
                  f"{error.cmd[1]}", flush=True)
        else:
            raise ValueError("a false postcondition was accepted")


def moved(project, prefix):
    """The kit in another place, carrying the records so far, for a user who has none."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import install_proofs

    kit = project.work / "moved"
    (kit / "bin").mkdir(parents=True)
    (kit / "share").mkdir()
    for path in ("bin/rattle-host", "bin/antt-core", "share/rattle"):
        subprocess.run(["/bin/cp", "-cR", prefix / path, kit / path], check=True)
    shipped = kit / "share/rattle/proofs"
    shipped.mkdir()
    shutil.copytree(project.cache / "v1", shipped / "v1")
    before = project.cache, project.share, project.compiler
    project.share, project.compiler = kit / "share/rattle", kit / "bin/rattle-host"
    project.cache = project.work / "empty"
    for folder in (project.cache, project.cache / "v1"):
        folder.mkdir(mode=0o700)
    project.expect("moved kit, its own records", ())
    project.logic_was("moved kit", "hit")
    def fresh(label):
        project.cache = project.work / label
        for folder in (project.cache, project.cache / "v1"):
            folder.mkdir(mode=0o700)

    proof, = shipped.glob("v1/*/sibling.theorem")
    data = bytearray(proof.read_bytes())
    data[len(data) // 2] ^= 1
    proof.write_bytes(data)
    # The run above kept nothing of its own for a crate that it reused.
    project.expect("corrupt record in the kit", ("sibling",), ("sibling",))
    data[len(data) // 2] ^= 1
    proof.write_bytes(data)

    # The same records as the installer keeps them.
    stored = project.work / "stored"
    for path in sorted((shipped / "v1").rglob("*")):
        target = stored / path.relative_to(shipped / "v1")
        if path.is_file() and path.name != ".lock":
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open("rb") as read:
                install_proofs.store(read, target)
    (shipped / "v1").rename(project.work / "unpacked")
    stored.rename(shipped / "v1")
    packed, = shipped.glob("v1/*/sibling.theorem.z")
    for label, rebuilt, refused in (("compressed records in the kit", (), ()),
                                    ("one byte changed in a compressed file", ("sibling",), ("sibling",)),
                                    ("a compressed file cut short", ("sibling",), ("sibling",))):
        data = packed.read_bytes()
        if label.startswith("one byte"):
            packed.write_bytes(data[:40] + bytes([data[40] ^ 1]) + data[41:])
        elif label.startswith("a compressed file"):
            packed.write_bytes(data[:len(data) // 2])
        fresh(label.replace(" ", "-"))
        project.expect(label, rebuilt, refused)
        project.logic_was(label, "hit")
        packed.write_bytes(data)

    library = sorted((kit / "share/rattle/logic").rglob("*.antt"))[0]
    text = library.read_bytes()
    library.write_bytes(text + b"\n")
    fresh("changed-logic")
    notes = []
    try:
        project.verify(project.cache / "v1", notes)
    except subprocess.CalledProcessError as error:
        refused = error.cmd[1]
    else:
        refused = None
    project.logic = [event for event, name, *_ in notes if name == "logic"]
    project.logic_was("one byte more in a logic file", "rejected", "miss")
    if refused != "logic":
        raise ValueError(f"a changed logic file was not refused at the logic step: {refused}")
    print("PASS one byte more in a logic file: the logic step then refuses it", flush=True)
    library.write_bytes(text)

    subprocess.run(["/usr/bin/codesign", "-f", "-s", "-", "-i", "another", project.compiler], check=True)
    fresh("changed-compiler")
    project.expect("another compiler", CRATES, CRATES)
    project.logic_was("another compiler", "rejected", "miss")
    project.cache, project.share, project.compiler = before


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    check(parser.parse_args().prefix.resolve(strict=True))
