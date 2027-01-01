#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build guest.rs with rustc, right and with faults, and expect check.py to tell. No Rattle compiler is needed."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import check

GUEST = check.HERE / "guest.rs"

# What is changed in guest.rs, the scenario that has to notice it, and what that says.
FAULTS = {
    "two digits instead of three": ("{:.3} [", "{:.2} [", "counts", "print: .* bytes instead of"),
    "a number of another width": ("            r.more as i32,", "            r.more as i16,", "counts", "print: "),
    "a line waits for the next ones": (
        "    let mut out = io::stdout().lock();\n    for", "    let mut out = BufWriter::new(io::stdout().lock());\n    for",
        "counts", "locked: the line that ends at byte .* came with a later one"),
    "each row empties the buffer": (
        "        row!(index, writeln, out)?;\n    }\n    Ok(())\n}\n\n/// `Stdout`",
        "        row!(index, writeln, out)?;\n        out.flush()?;\n    }\n    Ok(())\n}\n\n/// `Stdout`",
        "counts", "buffered: .* writes of up to"),
    "a file with a small buffer": (
        '"file" => rows(&mut BufWriter::new(', '"file" => rows(&mut BufWriter::with_capacity(4096, ',
        "counts", "file: writes of"),
    "bytes past the recorder": (
        '"joined" => joined(count),', '"joined" => std::process::Command::new("/bin/echo").status().map(|_| ())?,',
        "counts", "joined: "),
    "a smaller buffer": (
        "    let mut out = BufWriter::new(io::stdout().lock());\n    for number",
        "    let mut out = BufWriter::with_capacity(4096, io::stdout().lock());\n    for number",
        "steps", "step 9: 8182 bytes instead of 2"),
    "a flush that is left out": ("    io::stdout().flush()?;\n", "", "steps", "step 4: 0 bytes instead of 1"),
    "a line that is written early": (
        '    print!("{}", 12);\n', '    print!("{}", 12);\n    io::stdout().flush()?;\n', "steps", "step 1: 2 bytes"),
    "an error message that waits": ('eprint!("{}", 9)', 'print!("{}", 9)', "steps", "step 5: said"),
    "an end that loses a line": ("process::exit(3)", "process::abort()", "steps", "process::exit gave"),
    "a short write that is taken as whole": (
        "io::stdout().write_all(all.as_bytes())?;", "let _ = io::stdout().write(all.as_bytes())?;",
        "short", "whole: .* bytes instead of 15370"),
    "a refused write that is given up": (
        "=> thread::sleep(Duration::from_micros(200)),", "=> return Ok(()),", "insisting", ".* bytes instead of"),
    "an error that is hidden": (
        "        Err(error) => eprintln!(\"{:?} {:?} {left}\", error.kind(), error.raw_os_error()),",
        "        Err(_) => eprintln!(\"no error\"),", "limited", "ended with status 0 and b'no error"),
    "a buffer that is written again": (
        "    let (_inner, left) = out.into_parts();\n    let left = left.unwrap().len();\n",
        "    let left = out.buffer().len();\n    let _ = out.flush();\n", "limited", "the last writes were"),
}


def problem(program, library, scenario):
    """What the check says of a program, in a process of its own, since `limited` lowers a limit in a child."""
    try:
        check.check(program, check.Recorder(library, program.parent), program.parent, [scenario])
    except ValueError as error:
        return str(error)
    return None


@unittest.skipUnless(shutil.which("rustc"), "needs rustc")
class CheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        made = tempfile.TemporaryDirectory()
        cls.addClassCleanup(made.cleanup)
        cls.folder, cls.source = Path(made.name), GUEST.read_text()
        cls.library = check.compiled(cls.folder)
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            cls.programs = dict(zip([None, *FAULTS], pool.map(cls.build, [None, *FAULTS])))

    @classmethod
    def build(cls, name):
        folder = Path(tempfile.mkdtemp(dir=cls.folder))
        old, new = FAULTS[name][:2] if name else ("", "")
        if name and cls.source.count(old) != 1:
            raise AssertionError(f"{name}: {old!r} is there {cls.source.count(old)} times")
        (folder / "guest.rs").write_text(cls.source.replace(old, new) if name else cls.source)
        subprocess.run(["rustc", "--edition", "2024", "-O", "-Awarnings", "guest.rs"], cwd=folder, check=True)
        return folder / "guest"

    def test_rust(self):
        """Rust's own library gives the same bytes at the same times."""
        with ProcessPoolExecutor() as pool:
            said = {}
            for scenario in check.SCENARIOS:
                folder = Path(tempfile.mkdtemp(dir=self.folder))
                program = Path(shutil.copy(self.programs[None], folder))
                said[scenario] = pool.submit(problem, program, self.library, scenario)
            for scenario in check.SCENARIOS:
                with self.subTest(scenario):
                    self.assertIsNone(said[scenario].result())

    def test_faults(self):
        with ProcessPoolExecutor() as pool:
            said = {name: pool.submit(problem, self.programs[name], self.library, scenario)
                    for name, (_, _, scenario, _) in FAULTS.items()}
            for name, (_, _, scenario, message) in FAULTS.items():
                with self.subTest(name):
                    self.assertRegex(said[name].result() or "passed", f"^{scenario}: {message}")


if __name__ == "__main__":
    unittest.main()
