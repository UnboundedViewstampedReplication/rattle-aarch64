# SPDX-License-Identifier: Apache-2.0
"""Exercise compare.py with native C fixtures. No Rattle compiler is required."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).with_name("compare.py").resolve()
CC = shutil.which("clang") or shutil.which("cc")
RUSTC = shutil.which("rustc")

# The deliberate state changes inject mismatches in a private test directory.
FIXTURE = r"""
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    if (argc < 2) return 7;
    const char *mode = argv[1];
    if (!strcmp(mode, "echo")) {
        int c;
        while ((c = getchar()) != EOF) putchar(c);
        if (argc > 2) fputs(argv[2], stderr);
        return 0;
    }
    if (!strcmp(mode, "slow")) { sleep(5); return 0; }
    if (!strcmp(mode, "large")) { for (;;) putchar('x'); }
    if (!strcmp(mode, "rust")) { puts("matched"); return 0; }
    if (!strcmp(mode, "same")) return 0;
    FILE *f = fopen("count", "a+");
    if (!f) return 8;
    fseek(f, 0, SEEK_END);
    long i = ftell(f);
    fputc('x', f);
    fclose(f);
    if (!strcmp(mode, "outlier")) puts(i ? "good" : "bad");
    if (!strcmp(mode, "different")) printf("%ld", i);
    if (!strcmp(mode, "stderr")) fprintf(stderr, "%ld", i);
    if (!strcmp(mode, "status")) return (int)i;
    return 0;
}
"""


@unittest.skipUnless(CC, "a C compiler is required")
class CompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temp.name)
        cls.binary = cls.folder / "native fixture"
        subprocess.run([CC, "-x", "c", "-", "-o", str(cls.binary)],
                       input=FIXTURE.encode(), check=True, timeout=60)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.counter = self.folder / "count"
        if self.counter.exists():
            self.counter.unlink()

    def invoke(self, *args, data=b""):
        return subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args)],
                              cwd=self.folder, input=data, capture_output=True, timeout=45)

    def test_binary_data_and_literal_arguments(self):
        data = bytes(range(256)) * 1024
        arg = "--name=$(touch unexpected)"
        p = self.invoke(self.binary, "echo", arg, data=data)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, data, arg.encode()))
        self.assertFalse((self.folder / "unexpected").exists())

    def test_explicit_input_and_triple_agreement(self):
        (self.folder / "a file").write_bytes(b"abc\0\xff")
        p = self.invoke("--triple", "--input", "a file", self.binary, "echo", data=b"other")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"abc\0\xff", b""))

    def test_duplicate_rejects_all_three_kinds_of_difference(self):
        for mode, field in [("different", b"stdout"), ("stderr", b"stderr"), ("status", b"status")]:
            p = self.invoke(self.binary, mode)
            self.assertEqual((p.returncode, p.stdout), (1, b""))
            self.assertIn(b"mismatch", p.stderr)
            self.assertIn(field, p.stderr)
            self.assertEqual(self.counter.read_bytes(), b"xx")
            self.counter.unlink()

    def test_triple_majority_replays_only_majority_and_reports_first_outlier(self):
        p = self.invoke("--triple", self.binary, "outlier")
        self.assertEqual((p.returncode, p.stdout), (1, b"good\n"))
        self.assertIn(b"2/3", p.stderr)
        self.assertIn(b"run 1", p.stderr)
        self.assertEqual(self.counter.read_bytes(), b"xxx")

    def test_no_majority(self):
        p = self.invoke("--triple", self.binary, "different")
        self.assertEqual((p.returncode, p.stdout), (1, b""))
        self.assertIn(b"no majority", p.stderr)

    def test_shared_nonzero_exit(self):
        p = self.invoke(self.binary)
        self.assertEqual(p.returncode, 7)
        self.assertIn(b"status 7", p.stderr)

    def test_failures_withhold_output(self):
        for args, why in [
            (["--timeout", "0.15", self.binary, "slow"], b"timed out"),
            (["--timeout", "nan", self.binary], b"--timeout"),
            ([self.binary, "large"], b"output"),
            (["missing-program"], b"missing"),
            (["--rust", "program.rt", self.binary], b".rs"),
            (["--triple", "--rust", "x.rs", self.binary], b"not allowed")
        ]:
            p = self.invoke(*args)
            self.assertEqual((p.returncode, p.stdout), (2, b""))
            self.assertIn(why, p.stderr)
        p = self.invoke(self.binary, "echo", data=b"x" * (8 * 1024 * 1024 + 1))
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertIn(b"input exceeds", p.stderr)

    @unittest.skipUnless(RUSTC, "rustc is required")
    def test_independent_rustc_build(self):
        rust = self.folder / "main.rs"
        rust.write_text('fn main() { println!("matched"); }\n')
        p = self.invoke("--rust", rust, self.binary, "rust")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"matched\n", b""))
        p = self.invoke("--rust", rust, self.binary, "same")
        self.assertEqual((p.returncode, p.stdout), (1, b""))
        self.assertIn(b"rustc", p.stderr)
        self.assertIn(b"stdout", p.stderr)
        rust.write_text("invalid source")
        p = self.invoke("--rust", rust, self.binary, "different")
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertIn(b"rustc failed", p.stderr)
        self.assertFalse(self.counter.exists())


if __name__ == "__main__":
    unittest.main()
