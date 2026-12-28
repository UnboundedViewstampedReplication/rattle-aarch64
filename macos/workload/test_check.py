#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the check on guest.rs as rustc builds it, right and wrong. No Rattle compiler is needed."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import check

SOURCE = Path(check.__file__).with_name("guest.rs").read_text()
SECONDS = 3

# Each fault replaces a line of guest.rs, and the check has to say what is wrong.
ONCE = {
    "a file loses its end unseen": (
        "    File::open(path)?.read_to_end(&mut found)?;\n",
        "    File::open(path)?.read_to_end(&mut found)?;\n"
        "    if path.contains(\"часть 7\") {\n        File::create(path)?.write_all(&bytes[1..])?;\n    }\n",
        "left other files or bytes: .'часть 7.bin'"),
    "a name is composed": ("A\\u{30a}ngstro\\u{308}m", "\\u{c5}ngstr\\u{f6}m", "answered 'name "),
    "a file is left over": ('    println!("file {}', '    File::create(format!("{folder}/лишний"))?;\n    println!("file {}',
                            "left other files or bytes: .'лишний'"),
    "a rename copies": ("fs::rename(format!", "fs::copy(format!", "status 101 and .*the old name is still there"),
    "a thread reads another part": ("SeekFrom::Start((n * PART_BYTES)", "SeekFrom::Start((n / 2 * PART_BYTES)",
                                    "answered 'joined 1 "),
    "an addition is lost": ("0..ADDITIONS {", "1..ADDITIONS {", "answered 'total 719964', not 'total 720000'"),
    "a key is lost": ("for n in 0..KEYS {\n        assert!(map.insert", "for n in 1..KEYS {\n        assert!(map.insert",
                      "status 101 and .*key 0 has another value"),
    "the map has another size": ('println!("map {}", map.len()', 'println!("map {}", map.capacity()', "answered 'map "),
    "the memory is never used": ('timed("memory", memory)',
                                 'timed("memory", || println!("memory 209715200 51200 209715200"))', "used only"),
    "it does not sleep": ("thread::sleep(SLEEP)", "()", "slept only"),  # a busy host can double a shorter sleep
    "the clock is slow": ("as_micros()", "as_micros() * 3 / 125", "slept only"),  # ticks of Apple's 24 MHz clock
    "the clock is fast": ("as_micros()", "as_nanos()", "times that cannot be"),
    "it stops before its end": ('    println!("done");\n', "", "the output has no end"),
}
SUSTAINED = {
    "memory is never freed": ("    fs::remove_file(&last)?;\n", "    fs::remove_file(&last)?;\n    std::mem::forget(map);\n",
                              "the memory in use grows"),
    "a file stays open": ("    fs::remove_file(&last)?;\n",
                          "    if number == 0 {\n        std::mem::forget(File::open(&last)?);\n    }\n"
                          "    fs::remove_file(&last)?;\n", "files stayed open"),
    "a file is left over": ("    fs::remove_file(&last)?;\n",
                            "    if number > 0 {\n        fs::remove_file(&last)?;\n    }\n", "sees other files in round 1"),
    "a round is skipped": ("rounds += 1;", "rounds += 2;", "worker 0 says"),
    "it stops early": ("as_secs() < seconds", "as_secs() < seconds - 1", "stopped after"),
}
ENDLESS = {
    "a thread never comes": (ONCE, "for n in 0..THREADS {\n        let (total", "for n in 1..THREADS {\n        let (total"),
    "the time is ignored": (SUSTAINED, "as_secs() < seconds", "as_secs() < seconds + 60"),
}


@unittest.skipUnless(shutil.which("rustc"), "needs rustc")
class CheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        made = tempfile.TemporaryDirectory()
        cls.addClassCleanup(made.cleanup)
        cls.folder = Path(made.name)
        cls.right = check.expected()

    def program(self, name, source, warnings="allow"):
        path = self.folder / f"{name}.rs"
        path.write_text(source)
        program = path.with_suffix("")
        subprocess.run(["rustc", "--edition", "2024", f"--{warnings}=warnings", "--crate-name", "guest", "-O", path,
                        "-o", program], check=True)
        return program

    def run_in(self, faults, program):
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            return (check.once(program, folder, self.right) if faults is ONCE
                    else check.sustained(program, folder, SECONDS))

    def message(self, faults, name, line, wrong):
        """What the check says of a program with this fault."""
        self.assertEqual(SOURCE.count(line), 1, name)
        try:
            self.run_in(faults, self.program(name, SOURCE.replace(line, wrong)))
        except ValueError as error:
            return str(error)

    def test_right(self):
        program = self.program("right", SOURCE, "deny")
        self.assertEqual(list(self.run_in(ONCE, program)["milliseconds"]), check.PARTS)
        self.assertGreaterEqual(self.run_in(SUSTAINED, program)["rounds"], check.THREADS)

    def test_faults(self):
        with ThreadPoolExecutor(4) as pool:
            found = [(name, message, pool.submit(self.message, faults, name, line, wrong))
                     for faults in (ONCE, SUSTAINED) for name, (line, wrong, message) in faults.items()]
        for name, message, said in found:
            with self.subTest(name):
                self.assertRegex(said.result() or "nothing", message)

    @mock.patch.multiple(check, WAIT=5, SLACK=5)
    def test_endless(self):
        for name, (faults, line, wrong) in ENDLESS.items():
            with self.subTest(name):
                self.assertRegex(self.message(faults, name, line, wrong) or "nothing", "no end after")


if __name__ == "__main__":
    unittest.main()
