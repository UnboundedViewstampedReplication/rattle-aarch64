#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the check on the host's own calls, right and wrong. No Rattle compiler is needed."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

import build
import check
import peer

SOURCE = Path(peer.__file__).read_text()

# Each fault replaces a line of peer.py, and the scenario has to notice it.
FAULTS = {
    "a taken lock is granted": ('        return "busy"\n', '        return "ok"\n', "contention"),
    "a taken lock is another error": ('        return "busy"\n', '        return "error 35"\n', "contention"),
    "the lock belongs to the process": ("fcntl.flock(fd, LOCKS[how])",
                                        "fcntl.lockf(fd, LOCKS[how])", "contention"),
    "shared locks are exclusive": ("fcntl.LOCK_SH | fcntl.LOCK_NB", "fcntl.LOCK_EX | fcntl.LOCK_NB", "contention"),
    "unlocking does nothing": ('"unlock": fcntl.LOCK_UN', '"unlock": fcntl.LOCK_EX', "contention"),
    "a wait gives up": ('"lock": fcntl.LOCK_EX,', '"lock": fcntl.LOCK_EX | fcntl.LOCK_NB,', "waiting"),
    "closing keeps the file open": ("os.close(files.pop(slot))", "files.pop(slot)", "release"),
    "a rename copies": ("os.rename(*words)", "__import__('shutil').copy(*words); os.unlink(words[0])", "renaming"),
    "O_NOFOLLOW is dropped": ('"n": os.O_NOFOLLOW', '"n": 0', "links"),
    "the error keeps the Mac's number": ("errno.ELOOP: 40", "errno.ELOOP: 62", "links"),
    "a race takes no lock": ('if locking != "none":', "if False:", "replace under wait"),
    "a race in place takes no lock": ('if locking != "none":', "if False:", "place under wait"),
    "a race never finds the lock taken": ("busy += 1", "pass", "place under try: the processes never met"),
    "an update is not atomic": ('os.rename(draft, "state")',
                                "__import__('shutil').copyfile(draft, 'state'); os.unlink(draft)",
                                "replace under wait"),
}


class CheckTests(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.folder = Path(made.name)

    def program(self, source):
        path = self.folder / "program.py"
        path.write_text(source)
        return [sys.executable, "-IB", str(path)]

    def test_host(self):
        found = check.check(check.PEER, self.folder)
        self.assertEqual(len(set(found["answers"].values())), 1)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_faults(self):
        scenarios = {it.__name__: it for it in check.SCENARIOS}
        for name, (line, wrong, scenario) in FAULTS.items():
            with self.subTest(name):
                self.assertIn(line, SOURCE)
                program = self.program(SOURCE.replace(line, wrong))
                with self.assertRaisesRegex(ValueError, "^" + scenario):
                    for _ in range(check.TRIES):  # a race may go well by chance
                        check.Pair(program, program, self.folder).run(scenarios[scenario.split(":")[0]])

    def test_repeated_race(self):
        """A race in which the processes miss each other is run again, and nothing else is."""
        for error, runs in (check.NeverMet, 3), (ValueError, 1):
            tried = []

            def scenario(start, folder):
                tried.append(folder)
                if len(tried) < 3:
                    raise error("no")
                return {}
            pair = check.Pair(check.PEER, check.PEER, self.folder)
            if error is ValueError:
                with self.assertRaisesRegex(ValueError, "^scenario: no"):
                    pair.run(scenario)
            else:
                pair.run(scenario)
            self.assertEqual(len(tried), runs)

    def test_one_wrong_process(self):
        line, wrong, _ = FAULTS["a taken lock is granted"]
        program = self.program(SOURCE.replace(line, wrong))
        for pair in (program, check.PEER), (check.PEER, program):
            with self.assertRaisesRegex(ValueError, "^contention"):
                check.Pair(*pair, self.folder).run(check.contention)

    def test_crash_and_silence(self):
        for source, message in (("raise SystemExit('broken')", "ended at .*broken"),
                                ("import sys\nfor line in sys.stdin: print('ok', flush=True)", "answered 'ok'"),
                                (SOURCE + "    sys.exit(3)\n", "ended with status 3")):
            program = self.program(source)
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                check.Pair(program, program, self.folder).run(check.contention)


class BuildTests(unittest.TestCase):
    def test_command(self):
        for target, name in build.TARGETS.items():
            command = build.command("rattle", build.HERE / "guest.rs", target, "o3", "out")
            self.assertEqual(command[command.index("--target") + 1], name)
            self.assertEqual(command[-1], f"guest={build.HERE / 'guest.rs'},core,std")

    def test_records(self):
        self.assertIn(f"const COPIES: usize = {peer.COPIES};", (build.HERE / "guest.rs").read_text())

    @unittest.skipUnless(shutil.which("rustc") and (platform.system(), platform.machine()) == ("Linux", "x86_64"),
                         "the flags in guest.rs are those of x86-64 Linux")
    def test_rustc(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "guest"
            subprocess.run(["rustc", "--edition", "2024", "-Dwarnings", build.HERE / "guest.rs", "-o", program],
                           check=True)
            check.check([str(program)], folder)


if __name__ == "__main__":
    unittest.main()
