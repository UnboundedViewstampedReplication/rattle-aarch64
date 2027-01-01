#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the stress check on small scripts and on guest.rs as rustc builds it, right and wrong."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import expected
import programs
import stress

SOURCE = programs.SEEDED["guest"].read_text(encoding="utf-8")
# Fails if another copy runs in the same place at the same time.
SHY = 'mkdir "{shared}/busy" || exit 3\nsleep 0.05\nrmdir "{shared}/busy"\necho fine\n'
# signals.rt's part, played by Python. It overlooks every signal number {lost}.
LISTENER = """import signal, sys
names = {names}
for number in names:
    signal.signal(number, lambda *_: None)  # macOS drops a blocked SIGWINCH that has no handler
signal.pthread_sigmask(signal.SIG_BLOCK, names)
print("ready", flush=True)
for number in range(1, 1000):
    got = signal.sigwait(names)
    if number != {lost}:
        print(names[got], flush=True)
    if got == signal.SIGTERM:
        break
"""
FAULTS = {
    "an addition can be lost": ("sum.fetch_add(mix(0, item), SeqCst);", """let old = sum.load(SeqCst);
                thread::yield_now();
                sum.store(old.wrapping_add(mix(0, item)), SeqCst);""", r"line 1 is 'queue \d+ \w+', not 'queue "),
    "a consumer tells nobody": ("                emptied.notify_one();\n", "", "no end after"),
    "a thread goes out of turn": ("it.0 % threads != own", "it.0 % threads + 1 < own", "line 2 is 'ring "),
    "a message is dropped": ("sender.send((own, number)).unwrap();",
                             "if number != 7 {\n sender.send((own, number)).unwrap();\n}",
                             "line 4 is 'channel 0 "),
    "a task is not woken": ("        if let Some(waker) = waker {", "        if let (Some(waker), true) = (waker, value != 5) {",
                            "no end after"),
    "a write is torn": ("it.0 += own as u64 + 1;\n", "it.0 += own as u64 + 1;\n                    drop(it);\n"
                        "                    thread::yield_now();\n                    let mut it = pair.write().unwrap();\n",
                        "status 134, not 0"),
}


class Scripts(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.folder = Path(made.name).resolve()
        self.programs = {}

    def add(self, label, text, output="", shell="/bin/sh", **said):
        program = self.folder / label
        program.write_text(f"#!{shell}\n{text}")
        program.chmod(0o755)
        self.programs[label] = {"name": label, "seeded": False, "alone": False, "status": 0, "signal": None,
                               "arguments": [], "output": output, **said}

    def results(self, repeat=8, jobs=4, timeout=60, again=3, seed=1):
        run = stress.Stress(self.folder, self.programs, seed, repeat, timeout)
        run.together(jobs)
        self.assertLessEqual(run.most, jobs)
        return run.report(again)

    def test_right(self):
        self.add("folder", 'test -d "$1" && test "$PWD" = "$1" && test -z "$(ls)" && touch mine && echo so\n', "so\n")
        self.add("words", 'echo "$2-$1"\nexit 7\n', "é-a b\n", arguments=["a b", "é"], status=7)
        self.add("slow", "sleep 0.5\n")
        found = self.results()
        self.assertEqual({name: (it["passed"], it["failed"]) for name, it in found.items()},
                         dict.fromkeys(self.programs, (8, 0)))
        self.assertGreaterEqual(min(found["slow"]["seconds"]), 0.5)

    def test_wrong(self):
        self.add("status", "exit 4\n")
        self.add("killed", "kill -TERM $$\n")
        self.add("more", "echo a\necho b\n", "a\n")
        self.add("less", "echo a\n", "a\nb\n")
        self.add("ending", "printf a\n", "a\n")
        whys = {name: it["first_failure"]["why"] for name, it in self.results(repeat=2).items()}
        self.assertEqual(whys, {
            "status": "status 4, not 0", "killed": "status 143, not 0", "more": "line 2 is 'b', not None",
            "less": "line 2 is None, not 'b'", "ending": "line 0 is 'other line ends', not ''"})

    def test_hang(self):
        self.add("asleep", "echo started\nexec sleep 100\n", "started\n")
        found = self.results(repeat=1, timeout=1, again=1)["asleep"]
        self.assertRegex(found["first_failure"]["why"], r"^no end after 1 seconds, with 0\.\d+ of processor time$")
        self.assertEqual(found["first_failure"]["stdout"], "started\n")
        self.assertTrue(found["first_failure"]["stuck"].strip())
        self.assertEqual(found["first_failure"]["alone"]["passed"], 0)

    def test_blocked_sample(self):
        """A `sample` that never answers doesn't stop the check."""
        sample = self.folder / "sample"
        sample.write_text("#!/bin/sh\nexec sleep 100\n")
        sample.chmod(0o755)
        with (mock.patch.object(stress, "SAMPLE", str(sample)), mock.patch.object(stress, "SAMPLE_WAIT", 1),
              mock.patch("platform.system", return_value="Darwin")):
            self.assertEqual(stress.threads(1), f"{sample} gave no answer in 1 seconds")

    def test_failure_only_beside_others(self):
        """The first failure is the first in the order of the starts, and alone it passes."""
        self.add("shy", SHY.format(shared=self.folder), "fine\n")
        found = self.results(repeat=12)["shy"]
        self.assertGreater(found["failed"], 0)
        first = found["first_failure"]
        self.assertEqual((first["place"], first["run"]), min((it["place"], it["run"]) for it in found["failures"]))
        self.assertEqual((first["status"], first["alone"]), (3, {"runs": 3, "passed": 3, "first_wrong": None}))

    def test_one_at_a_time(self):
        self.add("shy", SHY.format(shared=self.folder), "fine\n", alone=True)
        self.assertEqual(self.results(repeat=12)["shy"]["passed"], 12)

    def test_order(self):
        for name in "abc":
            self.add(name, "")
        plans = [stress.Stress(self.folder, self.programs, seed, 9, 1).plan for seed in (1, 1, 2)]
        self.assertEqual(plans[0], plans[1])
        self.assertNotEqual(plans[0], plans[2])
        self.assertEqual(sorted(plans[0]), sorted(plans[2]))

    def test_signals(self):
        names = "{" + ", ".join(f"signal.{sent}: {name!r}" for name, sent in
                                [*expected.SIGNALS.items(), ("Terminate", "SIGTERM")]) + "}"
        for lost, timeout, passed in ((0, 60, 4), (6, 3, 0)):
            self.add("signals", LISTENER.format(names=names, lost=lost), shell=sys.executable, seeded=True)
            found = self.results(repeat=4, timeout=timeout, again=1)["signals"]
            self.assertEqual(found["passed"], passed)
        self.assertRegex(found["first_failure"]["why"], "no end after")

    def test_command(self):
        self.add("odd.o3", "exit 1\n")
        self.add("fine.o3", "")
        (self.folder / "programs.json").write_text(json.dumps({"compiler_sha256": "0", "programs": self.programs}))
        command = [sys.executable, "-B", stress.__file__, self.folder, "--repeat", "3", "--seed", "5"]
        for more, status, failed in (([], 1, 3), (["--only", "fine"], 0, 0)):
            result = subprocess.run([*command, *more], capture_output=True, text=True)
            report = json.loads(result.stdout)
            self.assertEqual((result.returncode, report["failed"], report["seed"]), (status, failed, 5), result.stderr)


class Selection(unittest.TestCase):
    # The Mac workflows check out only a part of the repository.
    @unittest.skipUnless((programs.TESTS / "library/threads").is_dir(), "needs the library's tests")
    def test_programs(self):
        found = programs.select()
        self.assertEqual(len(found), 58)
        self.assertLessEqual(programs.ALONE, found.keys())
        for name, said in json.loads(stress.MAC.read_text(encoding="utf-8")).items():
            self.assertNotEqual((said["status"], said["output"]), (found[name]["status"], found[name]["output"]), name)
        self.assertEqual(found["programs/linux/signals/signals"]["signal"], "TERM")
        self.assertEqual(found["library/promised/promised"]["status"], 7)
        self.assertEqual(found["library/net/threads"]["output"], "xx\n3\n1\n")


def fault(found, mac):
    """What is wrong with the runs of the right guest. macOS can leave a `read` asleep after the other end's
    `shutdown` (README, lost-end.c): there up to three of the runs may not end, if the first passes alone."""
    whys = [it["why"] for it in found.get("failures", [])]
    if found["failed"] == 0 or (mac and len(whys) <= 3 and all(why.startswith("no end after") for why in whys)
                                and found["first_failure"]["alone"]["passed"] == 1):
        return None
    return whys


@unittest.skipUnless(shutil.which("rustc"), "needs rustc")
class Guest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        made = tempfile.TemporaryDirectory()
        cls.addClassCleanup(made.cleanup)
        cls.folder = Path(made.name).resolve()

    def results(self, name, source, repeat, timeout, again, warnings="allow"):
        """The report of one build of the guest, under its own name."""
        path = self.folder / f"{name.replace(' ', '-')}.rs"
        path.write_text(source, encoding="utf-8")
        subprocess.run(["rustc", "--edition=2024", f"--{warnings}=warnings", "-Cpanic=abort", "--crate-name=guest", "-O",
                        path, "-o", path.with_suffix("")], check=True)
        said = {"name": "guest", "seeded": True, "alone": False, "status": 0}
        run = stress.Stress(self.folder, {path.stem: said}, 3, repeat, timeout)
        run.together(4)
        return run.report(again)[path.stem]

    def test_right(self):
        found = self.results("right", SOURCE, 40, 60, 1, "deny")
        self.assertIsNone(fault(found, sys.platform == "darwin"))
        self.assertEqual((found["passed"] + found["failed"], len(set(found["seeds"]))), (40, 40))

    def test_only_the_hang_of_macos_is_let_through(self):
        def said(whys, alone):
            return {"failed": len(whys), "failures": [{"why": why} for why in whys],
                    "first_failure": {"alone": {"passed": alone}}}
        hang = "no end after 60 seconds, with 0.045 of processor time"
        self.assertIsNone(fault({"failed": 0}, False))
        self.assertIsNone(fault(said([hang] * 3, 1), True))
        for whys, alone, mac in (([hang], 1, False), ([hang] * 4, 1, True), ([hang], 0, True),
                                 ([hang, "status 134, not 0"], 1, True), (["line 2 is 'a', not 'b'"], 1, True)):
            self.assertIsNotNone(fault(said(whys, alone), mac), whys)

    def test_faults(self):
        def said(name, line, wrong):
            return self.results(name, SOURCE.replace(line, wrong), 8, 5, 1)
        with ThreadPoolExecutor(3) as pool:
            jobs = {name: pool.submit(said, name, line, wrong) for name, (line, wrong, _) in FAULTS.items()}
        for name, (line, _, message) in FAULTS.items():
            with self.subTest(name):
                self.assertEqual(SOURCE.count(line), 1)
                # Any failure counts, not the first alone: a hang of macOS can come before the planted fault.
                self.assertRegex("\n".join(each["why"] for each in jobs[name].result().get("failures", [])), message)


class Reference(unittest.TestCase):
    def test_random(self):
        """The first numbers of SplitMix64 from 0, as published with it."""
        chosen = expected.Random(0, 0)
        self.assertEqual([chosen.next() for _ in range(3)],
                         [0xe220a8397b1dcdaf, 0x6e789e6aa1b965f4, 0x06c45d188009454f])

    def test_signals(self):
        for seed in range(50):
            sent = expected.signals(random.Random(seed).getrandbits(64))
            self.assertTrue(10 <= len(sent) <= 40 and set(sent) <= expected.SIGNALS.keys())


if __name__ == "__main__":
    unittest.main()
