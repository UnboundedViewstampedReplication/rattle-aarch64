#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Controls for the edit session check. A stand-in script takes the place of the compiler."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import sessions
sys.path.append(str(sessions.MAC / "native"))
import boundary

# Its program is a script that holds the answers for the source that it was built from.
COMPILER = '''#!{python}
import json, os, pathlib, sys, time
fault = {fault!r}
answers = json.loads(pathlib.Path({expected!r}).read_text())
versions = json.loads(pathlib.Path({versions!r}).read_text())
output = pathlib.Path(sys.argv[sys.argv.index("--output") + 1])
source = next(arg for arg in sys.argv if arg.startswith("shapes=")).partition("=")[2].split(",")[0]
stays = "--incremental" in sys.argv or "--watch" in sys.argv
earlier = None

def build(text):
    global earlier
    state = next(name for name, it in versions.items() if text.endswith(it))
    aside = output.with_name("app.partial")
    if stays and output.exists() and fault != "old program stays":
        output.rename(aside)
    if answers[state] is None:
        print("error: mismatched types" + (" again" if stays and fault == "other message" else ""), file=sys.stderr)
        return fault == "false answer" and stays
    if stays and fault == "stale program" and state == "generic":
        state = "body"
    lines = dict(zip({seeds!r}, answers[state]["lines"]))
    aside.unlink(missing_ok=True)
    new = output.with_name("new")
    new.write_text("#!" + sys.executable + "\\nimport sys\\nfor line in sys.stdin:\\n"
                   f"    print({{lines!r}}[int(line)], flush=True)\\n")
    new.chmod(0o700)
    new.rename(output)
    return True

text = pathlib.Path(source).read_text()
good = build(text)
if not stays:
    sys.exit(not good)
while True:
    print("ok" if good else "failed", flush=True)
    if "--incremental" in sys.argv:
        if not sys.stdin.readline():
            break
    else:
        while pathlib.Path(source).read_text() == text:
            time.sleep(0.01)
    text = pathlib.Path(source).read_text()
    good = build(text)
if fault != "set aside for good":
    output.with_name("app.partial").unlink(missing_ok=True)
sys.exit(not good)
'''


class Controls(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def session(self, mode, fault=""):
        work = self.root / f"{mode} {fault}"
        work.mkdir()
        (work / "versions").write_text(json.dumps(sessions.versions()))
        compiler = work / "rattle"
        compiler.write_text(COMPILER.format(python=sys.executable, fault=fault, expected=str(sessions.EXPECTED),
                                            versions=str(work / "versions"), seeds=sessions.SEEDS))
        compiler.chmod(0o700)
        library = work / "library"
        for name in sessions.cross.LIBRARY:
            (library / name / "src").mkdir(parents=True)
            (library / name / "src/lib.rt").touch()
        project = sessions.Project(work / "sources")
        with mock.patch.object(sessions.platform, "system", return_value="stand-in"), \
                mock.patch.object(sessions, "compare_code", return_value={}):
            builder = sessions.Builder(compiler, library, work, 2)
            return sessions.session(builder, project, json.loads(sessions.EXPECTED.read_text()), "quick", mode)

    def test_a_right_session_passes(self):
        for mode in sessions.MODES:
            seen = self.session(mode)
            self.assertEqual(tuple(seen), (*sessions.STATES, "end"))
            self.assertEqual((seen["invalid"]["answer"], seen["invalid"]["left"]), ("failed", ["app.partial"]))
            self.assertEqual(seen["repair"]["still_running"], "revert")

    def test_a_wrong_session_is_noticed(self):
        for fault, reason in (("old program stays", "failed and left a program"),
                              ("stale program", "generic in incremental quick answers"),
                              ("other message", "said .* again"), ("false answer", "gave ok"),
                              ("set aside for good", "left .*app.partial")):
            with self.subTest(fault), self.assertRaisesRegex(ValueError, reason):
                self.session("incremental", fault)

    def test_edits(self):
        texts = sessions.versions()
        self.assertEqual(tuple(texts), sessions.STATES)
        self.assertEqual(texts["original"], texts["revert"])
        self.assertEqual(len(set(texts.values())), len(texts) - 1)

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_expected_answers_are_rustcs(self):
        answers = sessions.reference(self.root)
        self.assertEqual(answers, json.loads(sessions.EXPECTED.read_text()))
        seen = [json.dumps(it) for state, it in answers.items() if state != "revert"]
        self.assertEqual(len(set(seen)), len(seen), "an edit has no effect")

    def test_a_process_that_says_nothing(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as stream:
            lines = sessions.Lines(stream)
            os.write(write, b"ok\nhal")
            self.assertEqual(lines.next(), "ok")
            with self.assertRaisesRegex(ValueError, "in time"):
                lines.next(0.01)
            os.close(write)
            with self.assertRaisesRegex(ValueError, "ended before"):
                lines.next()

    def test_code_is_compared_without_addresses(self):
        def program(folder, gap, constant):
            """`caller` calls `callee`, forms an address, and adds a constant to something else."""
            code = {"caller": [0x94000000 | (16 + gap) // 4, 0x90000000 | gap << 5, 0x91000000 | gap << 10,
                               0x91000021 | constant << 10], "callee": [0xd65f03c0]}
            places = {"caller": 0, "callee": 16 + gap}
            data = bytearray(24 + gap)
            for name, at in places.items():
                struct.pack_into(f"<{len(code[name])}I", data, at, *code[name])
            path = self.root / folder
            path.write_bytes(data)
            return path, [(name, 0x1000 + at, len(code[name]) * 4, at) for name, at in places.items()]

        def compared(one, two):
            (ours, first), (theirs, second) = one, two
            with mock.patch.object(sessions.validate, "_functions", side_effect=[first, second]):
                return sessions.compare_code(ours, theirs)

        clean = program("clean", 4, 7)
        self.assertEqual(compared(program("moved", 64, 7), clean),
                         {"same": 2, "different": [], "only_clean": [], "only_session": 0})
        self.assertEqual(compared(program("edited", 64, 8), clean)["different"], ["caller"])
        # A moved function leaves a jump to its new place, where its symbol is.
        path, found = program("jump", 64, 7)
        data = bytearray(path.read_bytes())
        data[84:88] = data[80:84]
        struct.pack_into("<I", data, 80, 0x14000001)
        path.write_bytes(data)
        self.assertEqual(compared((path, [found[0], ("callee", 0x1000 + 84, 4, 84)]), clean)["different"], [])
        path, found = program("other", 64, 7)
        renamed = [(name.replace("callee", "other"), *rest) for name, *rest in found]
        self.assertEqual(compared((path, renamed), clean),
                         {"same": 0, "different": ["caller"], "only_clean": ["callee"], "only_session": 1})

    def test_unexpected_code_is_noticed(self):
        same = {"same": 9, "different": [], "only_clean": [], "only_session": 5}

        def verdict(session, other, **changes):
            sessions.verify({"sessions": {session: {"body": {"functions": {other: {**same, **changes}}},
                                                    "invalid": {"answer": "failed"}}}})

        verdict("watch-baseline", "clean build", different=["_start"])
        verdict("watch-quick", "clean build", different=["_start", "app::main"])
        verdict("watch-quick", "new session")
        for case in (("watch-baseline", "clean build", {"different": ["_start", "app::main"]}),
                     ("watch-baseline", "new session", {"different": ["_start"]}),
                     ("watch-quick", "new session", {"different": ["app::main"]}),
                     ("watch-quick", "clean build", {"only_clean": ["app::main"]})):
            with self.subTest(case), self.assertRaisesRegex(ValueError, "body in watch-.*app::main|_start"):
                verdict(*case[:2], **case[2])

    def test_recorded_runs(self):
        for system in ("mac", "linux"):
            report = json.loads(Path(sessions.__file__).with_name(f"sessions-results-{system}.json").read_text())
            sessions.verify(report)
            self.assertEqual(set(report["sessions"]), {f"{mode}-{level}" for mode in sessions.MODES
                                                       for level in sessions.LEVELS})
            for states in (*report["sessions"].values(), {**report["live"], "end": None}):
                self.assertEqual(tuple(states), (*sessions.STATES, "end"))

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_symbols_are_sorted_for_the_mac_writer(self):
        """The writer refuses a patched file as it is, and takes the same bytes with sorted symbols."""
        with contextlib.chdir(self.root):
            sessions.mir_replay.translator(Path("."))
        whole, start = boundary.guest(1024), boundary.RX
        table = struct.unpack_from("<Q", whole, 40)[0]
        symbols, size = struct.unpack_from("<QQ", whole, table + 2 * 64 + 24)
        length = struct.unpack_from("<Q", whole, symbols + 16)[0]

        def patched(*entries):
            """The spare room is the second half of the code, and a function in it is listed before the entry."""
            names, listed = b"\0_spare\0f\0", b"".join(struct.pack("<IBBHQQ", *it) for it in entries)
            data = bytearray(whole[:symbols] + listed + names)
            sections = bytearray(whole[table:table + 3 * 64]) + bytes(64)
            struct.pack_into("<QQI", sections, 2 * 64 + 24, symbols, len(listed), 3)
            struct.pack_into("<IIQQQQ", sections, 3 * 64, 0, 3, 0, 0, symbols + len(listed), len(names))
            struct.pack_into("<Q", data, 40, len(data))
            struct.pack_into("<H", data, 60, 4)
            return bytes(data + sections)

        half = length // 8 * 4
        room, moved, entry = ((1, 0x12, 0, 1, start + half, length - half),
                              (8, 0x12, 0, 1, start + half + 4, length - half - 4), (8, 0x12, 0, 1, start, half))

        def refused(data):
            (self.root / "elf").write_bytes(data)
            result = subprocess.run([self.root / "translator", self.root / "elf", self.root / "s"],
                                    capture_output=True, text=True)
            return "invalid executable function" in result.stderr if result.returncode else False

        clean = patched(entry, moved)
        self.assertFalse(refused(clean))
        # What comes before is the file's header, which says where its tables are.
        code = lambda: (self.root / "s").read_text().partition(".section __RTEXT")[2]
        wanted = code()
        self.assertIn("b L_stub1\n", wanted)
        for entries in ((moved, entry), (entry, room, moved), (moved, room, entry)):
            data = patched(*entries)
            self.assertTrue(refused(data))
            fixed = sessions.in_order(data)
            self.assertEqual((fixed[:symbols], len(fixed)), (data[:symbols], len(data)))
            self.assertFalse(refused(fixed))
            self.assertEqual(code(), wanted)


if __name__ == "__main__":
    unittest.main()
