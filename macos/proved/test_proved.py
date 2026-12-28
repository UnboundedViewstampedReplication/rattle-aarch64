#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Shows that check.py keeps the three outcomes apart, with stand-ins for the compiler, the emitter and the linker."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
import check
from check import corpus

HERE = Path(__file__).resolve().parent
# It writes what the driver looks for. A word in the program's source decides what happens to it.
COMPILER = f"""#!{sys.executable}
import os, pathlib, signal, sys
action, name, output = sys.argv[1], sys.argv[3], pathlib.Path(sys.argv[7])
with open(pathlib.Path(__file__).with_name("calls"), "a") as calls:
    calls.write(f"{{action}} {{name}}\\n")
roots = [it for it in sys.argv[8:] if it.endswith((".rt", ".theorem"))]
text = "".join(pathlib.Path(it).read_text() for it in roots if pathlib.Path(it).name in ("main.rt", f"{{name}}.theorem"))
if "KILLED" in text:
    os.kill(os.getpid(), signal.SIGKILL)
if "FALSE" in text and action == "theorem":
    sys.exit("note: looking\\nerror: `main` has open goals\\n  goal returns, line 1 : a = b")
if action == "logic":
    output.mkdir()
else:
    output.write_text(text or "MIR")
if action == "verdict" and "AXIOM" in text:
    pathlib.Path(f"{{output}}.axioms").write_text("axiom Prim.Axiom.lem")
"""
EMITTER = f"""#!{sys.executable}
import sys
text = sys.stdin.read()
if "UNSUPPORTED" in text:
    sys.exit("error: no code for this")
print("#!/bin/sh")
print("// link: -Wl,-segaddr,__RRO,0x1 -Wl,-segprot,__RRO,r,r -Wl,-segaddr,__RTEXT,0x1 -Wl,-segprot,__RTEXT,rx,rx"
      " -Wl,-segaddr,__RDATA,0x1 -Wl,-segprot,__RDATA,rw,rw" if "UNLINKED" not in text else "")
sys.stdout.write(text)
"""
# The "image" is a script. The linker makes a program of it that runs its last line.
LINK = '{ echo "#!/bin/sh"; tail -n 1 "$1"; } > "$2" && chmod +x "$2"\n'


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def tools(command, **options):
    """Apple's tools, which this test doesn't need."""
    if str(command[0]) in ("/usr/bin/clang", "/usr/bin/codesign"):
        return subprocess.CompletedProcess(command, 0)
    return REAL(command, **options)


REAL = check.execute


class Stages(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        self.top = Path(top.name).resolve()
        prefix = self.top / "prefix"
        share = prefix / "share/rattle"
        shutil.copytree(check.ROOT / "macos/package/dev/host", share / "host")
        (share / "macos").mkdir()
        shutil.copyfile(check.ROOT / "macos/cross.py", share / "macos/cross.py")
        for name in ("core", "os", "access", "global", "alloc", "heap", "std"):
            script(share / f"library/{name}/src/lib.rt", "")
            shutil.copyfile(check.RATTLE / f"library/{name}/BUILD.bazel", share / f"library/{name}/BUILD.bazel")
        script(share / "logic/hashes", "native 0\n")
        script(prefix / "bin/rattle-host", COMPILER)
        script(prefix / "bin/antt-core", "")
        script(share / "host/rattle-emit", EMITTER)
        saved = {name: sys.modules.pop(name, None) for name in ("build", "proof", "cross", "proof_cache", "proof_inputs")}
        self.addCleanup(lambda: [sys.modules.pop(it, None) for it in saved])
        self.addCleanup(setattr, sys, "path", list(sys.path))
        with mock.patch.object(check, "execute", tools):
            self.checker = check.Checker(prefix, self.top / "work", self.top / "rattle")
        script(self.top / "link.sh", LINK)
        self.checker.driver.cross.LINK = self.top / "link.sh"
        self.checker.refused_limits = []
        for patch in (mock.patch.object(check, "execute", tools), mock.patch.object(subprocess, "run", self.checker.step),
                      mock.patch.dict(os.environ)):
            patch.start()
            self.addCleanup(patch.stop)
        self.calls = prefix / "bin/calls"
        self.checker.prove_library()

    def entry(self, name, words, ending="exit 0", stdout=b""):
        path = f"tests/{name}/main.rt"
        script(self.top / "rattle" / path, f"{words}\n")
        empty = {"sha256": corpus.digest(b""), "size": 0}
        output = self.top / f"{name}.stdout"
        output.write_bytes(stdout)
        wanted = {"sha256": corpus.digest(stdout), "size": len(stdout), "file": str(output)}
        source = {"path": path, "sha256": check.digest(self.top / "rattle" / path)}
        case = {"id": name, "label": name, "sources": [source],
                "protocols": {"declared": {"arguments": ["$SCRATCH"], "ulimits": []}},
                "expect": {"declared": {"ending": ending, "stdout": wanted if stdout else empty, "stderr": empty}}}
        return {"case": case, "package": f"tests/{name}", "root": path, "crate": "upstreams",
                "deps": ["core", "std"]}

    def outcomes(self, *words, **options):
        row = self.checker.one(self.entry(*words, **options))
        return [row[stage]["outcome"] for stage in check.STAGES], row

    def kept(self, name):
        return self.checker.work / "mir" / f"{name}.mir"

    def test_a_program_that_passes(self):
        found, row = self.outcomes("good", "echo right", stdout=b"right\n")
        self.assertEqual(found, ["accepted", "built", "same"])
        self.assertEqual(corpus.digest(self.kept("good").read_bytes()), row["mir"]["sha256"])
        self.assertEqual(row["assumes"], {"axioms": "", "notes": []})

    def test_the_program_does_something_else(self):
        found, row = self.outcomes("other", "echo wrong; exit 3", stdout=b"right\n")
        self.assertEqual(found, ["accepted", "built", "differs"])
        self.assertEqual(row["run"]["wrong"], ["exit 3, not exit 0", "stdout"])
        self.assertEqual(row["run"]["lines"], {"stdout": [["right", "wrong"]]})

    def test_a_refused_proof_leaves_nothing(self):
        found, row = self.outcomes("false", "echo FALSE")
        self.assertEqual(found, ["refused", "not reached", "not reached"])
        self.assertEqual(row["proof"]["reason"], ["error: `main` has open goals", "goal returns, line 1 : a = b"])
        self.assertFalse(self.kept("false").exists())

    def test_a_compiler_that_dies_is_no_refusal(self):
        found, row = self.outcomes("killed", "echo KILLED")
        self.assertEqual(found, ["failed", "not reached", "not reached"])
        self.assertEqual((row["proof"]["at"], row["proof"]["status"]), ("theorem", -9))

    def test_accepted_without_code(self):
        found, row = self.outcomes("unsupported", "echo UNSUPPORTED")
        self.assertEqual(found, ["accepted", "refused", "not reached"])
        self.assertEqual((row["code"]["at"], row["code"]["reason"]), ("emit", ["error: no code for this"]))
        self.assertTrue(self.kept("unsupported").exists())
        found, row = self.outcomes("unlinked", "echo UNLINKED")
        self.assertEqual((found[1], row["code"]["at"]), ("refused", "check"))

    def test_axioms_are_kept(self):
        self.assertEqual(self.outcomes("axiom", "echo AXIOM >&2")[1]["assumes"]["axioms"], "axiom Prim.Axiom.lem")

    def test_the_library_is_proved_once(self):
        before = self.calls.read_text().splitlines()
        self.assertEqual(before.count("theorem std"), 1)
        for name in ("one", "two"):
            self.outcomes(name, "true")
        self.assertEqual(self.calls.read_text().splitlines()[len(before):],
                         ["theorem one", "verdict one", "theorem two", "verdict two"])

    def test_own_proofs_keep_the_crates_name(self):
        entry = self.entry("own", "true")
        script(self.top / "rattle/tests/own/proofs/Lib.antt", "import Rattle.upstreams")
        row = self.checker.one(entry)
        self.assertEqual((row["proof"]["outcome"], row["proof"]["crate"], list(row["proof"]["own"])),
                         ("accepted", "upstreams", ["proofs/Lib.antt"]))
        self.assertEqual(self.calls.read_text().splitlines()[-2:], ["theorem upstreams", "verdict upstreams"])

    def test_other_inputs_are_refused(self):
        entry = self.entry("edited", "true")
        script(self.top / "rattle/tests/edited/main.rt", "false\n")
        with self.assertRaisesRegex(ValueError, "isn't as frozen"):
            self.checker.one(entry)
        (self.checker.base / "std.theorem").write_text("another")
        with self.assertRaisesRegex(ValueError, "std.theorem of the library's proof has changed"):
            self.checker.prove_library()


class Record(unittest.TestCase):
    """The recorded run, and changes to it that `judge` has to notice."""

    def setUp(self):
        self.record = corpus.load(HERE / "results.json")

    def row(self, *outcomes):
        return next(it for it in self.record["programs"]
                    if [it[stage]["outcome"] for stage in check.STAGES][:len(outcomes)] == list(outcomes))

    def test_as_recorded(self):
        self.assertEqual(check.judge(self.record), [])

    def test_the_kept_mir(self):
        """The archive holds what each verdict accepted, and nothing else."""
        with tarfile.open(HERE / "mir.tar.xz") as archive:
            kept = {Path(it.name).stem: corpus.digest(archive.extractfile(it).read()) for it in archive if it.isfile()}
        self.assertEqual(kept, {corpus.label(it["id"]): it["mir"]["sha256"] for it in self.record["programs"]})

    def test_changes(self):
        fewer = self.record | {"programs": self.record["programs"][1:]}
        self.assertIn("not one row", "\n".join(check.judge(fewer)))
        row = self.row("accepted", "built", "same")
        for stage, found, said in (("proof", {"outcome": "refused", "reason": ["x"]}, "though the stage before it did not"),
                                   ("code", {"outcome": "refused"}, "for no reason"),
                                   ("code", check.NOT_REACHED, "though the stage before it passed")):
            with mock.patch.dict(row, {stage: found}):
                self.assertIn(said, "\n".join(check.judge(self.record)))
        del row["mir"]
        self.assertIn("says otherwise", "\n".join(check.judge(self.record)))


if __name__ == "__main__":
    unittest.main()
