#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Change one input at a time and compare the warm proof check with a fresh one."""
import argparse
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

from cache_control import CRATES, Project

LIBRARY = "pub fn choice() -> u8 ensures { result ≡ specs.status } { 0 }\n"
TERM = """\
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where
from Rattle.helper.crate.needs use choice-needs
pub choice {𝓁} : choice-needs {𝓁}
choice = record { returns = λ _. omega }
"""


class Proved(Project):
    """The same graph, where the library has its own specification and proof term."""

    def __init__(self, prefix, work):
        super().__init__(prefix, work)
        for name in ("specs", "proofs", "src"):
            (work / "helper" / name).mkdir(parents=True)
        self.library, self.term = work / "helper/src/lib.rt", work / "helper/proofs/Lib.antt"
        self.library.write_text(LIBRARY)
        self.term.write_text(TERM)
        (work / "helper/specs/Lib.antt").write_text(
            "from Prim.Native.Nat use ℕ\nabbrev pub status : ℕ\nstatus = 0\n")
        (work / "caller.rt").write_text("pub fn choice() -> u8 { helper::choice() }\n")
        manifest = work / "app.crates"
        manifest.write_text(manifest.read_text().replace("helper helper.rt", "helper helper/src/lib.rt"))

    def diagnostic(self, cache):
        """The failing step and what the compiler said, without the driver's progress."""
        sys.stderr.flush()
        saved = os.dup(2)
        with tempfile.TemporaryFile() as log:
            os.dup2(log.fileno(), 2)
            try:
                self.verify(cache)
            except subprocess.CalledProcessError as error:
                step = f"{error.cmd[3]} {error.cmd[1]}"
            else:
                raise ValueError("the changed project was accepted")
            finally:
                sys.stderr.flush()
                os.dup2(saved, 2)
                os.close(saved)
            log.seek(0)
            said = [line for line in log.read().decode().splitlines()
                    if not line.startswith("Rattle ")]
        return step, "\n".join(said)

    def refuse(self, label):
        warm = self.diagnostic(self.cache / "v1")
        fresh = self.diagnostic(None)
        if warm != fresh or not warm[1]:
            raise ValueError(f"{label}: warm and fresh disagree\n{warm}\n{fresh}")
        print(f"PASS {label}: refused at {warm[0]}, same {len(warm[1].splitlines())}-line "
              "diagnostic warm and fresh", flush=True)


def interrupt(project, prefix):
    """Kill the whole check, compiler included, while it proves the caller."""
    command = [sys.executable, "-B", Path(__file__).resolve(), prefix, "--interrupted", project.work]
    with subprocess.Popen(command, stderr=subprocess.PIPE, text=True,
                          start_new_session=True) as child:
        for line in child.stderr:
            if line.startswith("Rattle theorem caller"):
                os.killpg(child.pid, signal.SIGKILL)
                break
        child.stderr.read()
    if child.returncode != -signal.SIGKILL:
        raise ValueError(f"the check was not interrupted, status {child.returncode}")


def records(project):
    return {p.relative_to(project.cache): p.read_bytes()
            for p in project.cache.glob("v1/*/*") if p.is_file()}


def check(prefix):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        project = Proved(prefix, work)
        project.expect("cold", CRATES)

        project.term.write_text(TERM.replace("λ _. omega", "λ _. 8"))
        project.refuse("broken proof term")
        project.term.write_text(TERM.replace("λ _. omega", "λ h. omega"))
        project.expect("changed proof term", ("helper", "caller"), ("helper",))

        project.library.write_text(LIBRARY + "pub fn extra() -> u8 { 1 }\n")
        project.expect("changed interface", ("helper", "caller"), ("helper",))
        project.library.write_text(LIBRARY.replace("-> u8", "-> u16"))
        project.refuse("changed interface that the caller no longer fits")

        project.library.write_text(LIBRARY + "pub fn other() -> u8 { 2 }\n")
        before = records(project)
        interrupt(project, prefix)
        if records(project) != before:
            raise ValueError("the interrupted check changed the cache")
        project.expect("after an interrupted proof", ("helper", "caller"), ("helper",))

        # Another compiler: the same code under another signature, so other bytes.
        tools = work / "compiler"
        tools.mkdir()
        for name in ("rattle-host", "antt-core"):
            shutil.copy(prefix / "bin" / name, tools / name)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--identifier", "changed",
                        tools / "rattle-host"], check=True, capture_output=True)
        if (tools / "rattle-host").read_bytes() == (prefix / "bin/rattle-host").read_bytes():
            raise ValueError("the compiler copy did not change")
        project.build.COMPILER = tools / "rattle-host"
        project.expect("changed compiler", CRATES, ("helper", "caller", "sibling", "core"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--interrupted", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    prefix = args.prefix.resolve(strict=True)
    if args.interrupted:
        project = Proved.__new__(Proved)
        project.attach(prefix, args.interrupted)
        project.verify(project.cache / "v1")
    else:
        check(prefix)
