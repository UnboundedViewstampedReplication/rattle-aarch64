#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the check on substitute programs, good and bad. No Rattle compiler is needed.

Set RATTLE_RAYTRACER_RUSTC to a rustc to also build the reference and check its small pictures.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import check
import demo
import measure
import reference

# FAULT is replaced by a line that spoils one program.
PROGRAM = """#!{python} -IS
import os, sys, threading, time
kind, scene, width, height = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
header = b"P6 %d %d 255\\n" % (width, height)
pixels = bytes(i * len(scene) % 251 for i in range(3 * width * height))
workers = 4 if kind == "fast" else 0
FAULT
threads = [threading.Thread(target=time.sleep, args=(0.5,)) for _ in range(workers)]
for it in threads: it.start()
for it in threads: it.join()
sys.stdout.buffer.write(b"the scene" if kind == "save" else header + pixels)
"""
CLAIM = """#!{python} -IS
import sys
if sys.stdin.buffer.read() != b"the scene": sys.exit(1)
pixels = bytes(i * len("desk") % 251 for i in range(432))
FAULT
sys.stdout.buffer.write(b"P6 16 9 255\\n" + pixels)
"""
# In the form of Apple's `time -l -o FILE PROGRAM...`.
TIME = """#!{python} -IS
import subprocess, sys
code = subprocess.run(sys.argv[4:]).returncode
open(sys.argv[3], "w").write('''        1.50 real         2.25 user         0.50 sys
                7000  maximum resident set size
                 900  instructions retired
                 300  cycles elapsed
                5000  peak memory footprint
''')
sys.exit(code)
"""
CASES = (("plain", "stairs", 4, 3, 2), ("fast", "stairs", 64, 36, 2))
FAULTS = {
    "wrong header": 'header = b"P6 %d %d 255\\n" % (height, width)',
    "bytes of pixels, not": "pixels = pixels[:-1]",
    "37 bytes of pixels, not 36": 'pixels += b"\\n"',
    "other pixels": "pixels = pixels[:-1] + bytes([pixels[-1] ^ 1])",
    "different pictures": "pixels = os.urandom(len(pixels))",
    "never more than 2 threads": "workers = min(workers, 1)",
    "5 threads, and the plain": "workers = 4",
    "exit status 3": "sys.stdout.buffer.write(header + pixels); sys.stdout.flush(); os._exit(3)",
    "exit status 0, b'late": 'print("late", file=sys.stderr)',
    "no end in": "time.sleep(60)",
}


DESK_FAULTS = {
    "another scene": ('if kind == "save": header, kind = b"other", "fast"', ""),
    "bytes of pixels, not": ("pixels = pixels[1:]", ""),
    "than the recorded ones": ("pixels = pixels[::-1]", ""),
    "than the independent build's": ("", "pixels = pixels[::-1]"),
    "claim: exit status 1": ("", "sys.exit(1)"),
}


def expected(scene, width, height):
    pixels = bytes(i * len(scene) % 251 for i in range(3 * width * height))
    return hashlib.sha256(b"P6 %d %d 255\n" % (width, height) + pixels).hexdigest()


def write(path, text, fault):
    path.write_text(text.replace("{python}", sys.executable).replace("FAULT", fault))
    path.chmod(0o755)
    return path


@unittest.skipUnless((demo.ROOT / "examples/ray_tracer").is_dir() and (demo.ROOT / "library").is_dir(),
                     "needs the example and the library in the checkout")
class SourceTests(unittest.TestCase):
    def test_crates_come_from_bazel(self):
        found = demo.crates()
        self.assertEqual(len(found), 21)
        self.assertEqual(found["machine"][0], "examples/ray_tracer/avx2/machine")
        self.assertCountEqual(found["demo"][1], ["core", "fast", "optics", "ordinary", "plain", "scenes", "std"])
        for name, deps in demo.cross.LIBRARY.items():
            self.assertCountEqual(found[name][1], deps, name)
        seen = set()
        for name, (_, deps, _) in found.items():
            self.assertLessEqual(set(deps), seen, name)
            seen.add(name)

    def test_options_come_from_bazel(self):
        words = demo.command("rattle", "out", 4)
        self.assertEqual(words[words.index("demo") + 1:words.index("--output")],
                         ["-O3", "--whole-program", "--no-fallback"])
        for level, option in (("baseline", ["--baseline"]), ("quick", [])):
            words = demo.command("rattle", "out", 4, level)
            self.assertEqual(words[words.index("demo") + 1:words.index("--output")], option)
        self.assertEqual(demo.options({"o3": True}), ["-O3"])
        for unknown in ({"o3": True, "stack_size": 1}, {"processor": "x86-64-v4"}):
            with self.assertRaisesRegex(ValueError, "no known option"):
                demo.options(unknown)

    def test_every_picture_has_a_digest(self):
        names = [f"{kind} {scene} {width}x{height}" for kind, scene, width, height, _ in check.CASES + check.FULL]
        self.assertEqual(list(json.loads(check.PICTURES.read_text())["pictures"]), names)


class CheckTests(unittest.TestCase):
    def run_check(self, fault, wait=20):
        wanted = {f"{kind} {scene} {width}x{height}": expected(scene, width, height)
                  for kind, scene, width, height, _ in CASES}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            return check.check(write(Path(tmp) / "demo", PROGRAM, fault), wanted, CASES, wait)

    def run_desk(self, fault, claim_fault):
        wanted = {"scene": hashlib.sha256(b"the scene").hexdigest(), "picture": expected("desk", 16, 9)}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            program = write(Path(tmp) / "demo", PROGRAM, fault)
            return check.check_desk(program, wanted, write(Path(tmp) / "claim", CLAIM, claim_fault))

    def test_good_programs_pass(self):
        found = self.run_check("")
        self.assertEqual([it["bytes"] for it in found.values()], [47, 6925])
        self.assertEqual(found["fast stairs 64x36"]["most_threads"], 5)
        self.assertTrue(self.run_desk("", "")["same_from_claim"])

    def test_every_fault_is_found(self):
        for message, fault in FAULTS.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.run_check(fault, wait=1 if "sleep" in fault else 20)
        for message, faults in DESK_FAULTS.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.run_desk(*faults)


class MeasureTests(unittest.TestCase):
    """With a substitute for Apple's /usr/bin/time, so that this runs anywhere."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.wanted = {f"{kind} {scene} {width}x{height}": expected(scene, width, height)
                       for kind, scene, width, height, _ in CASES}

    def use_time(self, **changed):
        text = TIME.replace("{python}", sys.executable)
        for name, new in changed.items():
            text = text.replace(name, new)
        clock = self.folder / "time"
        clock.write_text(text)
        clock.chmod(0o755)
        for it in (mock.patch.object(measure, "TIME", [str(clock), "-l", "-o"]),
                   contextlib.redirect_stderr(io.StringIO())):
            it.__enter__()
            self.addCleanup(it.__exit__, None, None, None)

    def render(self, **faults):
        # Without the threads, which only sleep.
        programs = {level: write(self.folder / level, PROGRAM, "workers = 0; " + faults.get(level, ""))
                    for level in ("baseline", "O3")}
        saved = []
        runs = measure.render(programs, 2, self.wanted, self.folder, CASES, lambda runs: saved.append(len(runs)))
        self.assertEqual(saved, list(range(1, 9)))
        return runs

    def test_every_run_is_recorded_in_turns(self):
        self.use_time()
        runs = self.render()
        self.assertEqual([it["level"] for it in runs], ["baseline", "O3"] * 2 + ["O3", "baseline"] * 2)
        for it in runs:
            self.assertEqual([it[name] for name in ("seconds", "user", "system", "most_resident", "most_memory",
                                                    "instructions", "cycles")], [1.5, 2.25, 0.5, 7000, 5000, 900, 300])

    def test_a_virtual_mac_counts_no_instructions(self):
        self.use_time(**{"900 ": "0 ", "300 ": "0 "})
        runs = self.render()
        self.assertTrue(all("instructions" not in it and "cycles" not in it for it in runs))
        self.assertTrue(all(it["most_memory"] == 5000 for it in runs))
        record = {"host": {"processor": "M", "cores": 1, "macos": "0"}, "renders": runs,
                  "builds": {"levels": {"O3": {"bytes": 1, "runs": [{"compile": runs[0], "link": runs[1]}]}}}}
        with contextlib.redirect_stdout(io.StringIO()) as said:
            measure.show(record)
        self.assertIn("| fast stairs 64x36 | O3 | 1.5 | 2.8 | 0 |  |  |", said.getvalue())

    def test_every_fault_is_found(self):
        self.use_time()
        for message, fault in (("O3: other pixels", FAULTS["other pixels"]), ("wrong header", FAULTS["wrong header"]),
                               ("exit status 3", FAULTS["exit status 3"]), ("b'late", FAULTS["exit status 0, b'late"])):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.render(O3=fault)
        self.use_time(real="wall")
        with self.assertRaisesRegex(ValueError, "unknown report of time"):
            self.render()

    def test_a_late_program_is_stopped(self):
        self.use_time()
        program = write(self.folder / "slow", PROGRAM, "time.sleep(60)")
        with self.assertRaises(measure.subprocess.TimeoutExpired):
            measure.spend([program, "fast", "stairs", "4", "3"], measure.TIMES, wait=0.5)


@unittest.skipUnless(os.environ.get("RATTLE_RAYTRACER_RUSTC"), "needs RATTLE_RAYTRACER_RUSTC")
class ReferenceTests(unittest.TestCase):
    def test_small_pictures(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            made = Path(tmp) / "made"
            reference.build(made, os.environ["RATTLE_RAYTRACER_RUSTC"])
            check.check(made / "demo", json.loads(check.PICTURES.read_text())["pictures"], check.CASES[:-1])
            for scene in ("town", "stairs"):
                file, _ = check.run("save", [made / "demo", "save", scene, "16", "9"])
                (Path(tmp) / scene).write_bytes(file)
                with (Path(tmp) / scene).open("rb") as f:
                    claimed, _ = check.run("claim", [made / "claim"], f)
                self.assertEqual(claimed, check.run("demo", [made / "demo", "fast", scene, "16", "9"])[0])


if __name__ == "__main__":
    unittest.main()
