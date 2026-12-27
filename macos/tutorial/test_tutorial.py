# SPDX-License-Identifier: Apache-2.0
"""Portable preflight. No test here claims to compile or prove Rattle."""
import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import tutorial as lesson


def action_fixture(package):
    prefix = f"{package}/" if package else ""
    common = ["--checked-logic", "logic", "--crate-name", "program", "--output"]
    actions = [{"mnemonic": "RattleTheorem", "targetId": 2, "arguments": [
        "rattle", "theorem", *common, "program.theorem", "--antt",
        "Lib.antt=" + prefix + "proofs/Lib.antt", prefix + "src/main.rt"]},
        {"mnemonic": "RattleVerdict", "targetId": 2, "arguments": [
            "rattle", "verdict", *common, "program.verdict", "program.theorem"]}]
    return {"targets": [{"id": 2, "label": f"//{package}:program"}], "actions": actions}


class Tutorial(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.tree = Path(work.name).resolve()
        (self.tree / ".bazelversion").write_text("9.3.1\n")
        self.workspace = self.tree / "lesson"
        with contextlib.redirect_stdout(io.StringIO()):
            lesson.prepare(self.workspace, self.tree)

    def test_standalone_and_homebrew_examples(self):
        keg = self.tree / "Cellar/rattle-arm64/0.1.0"
        payload = keg / "libexec"
        (payload / "bin").mkdir(parents=True)
        (payload / "examples").mkdir()
        example = payload / "examples/hello.rt"
        example.write_text("fixture")
        for name in ("rattle-mac", "rattle-bootstrap"):
            (payload / "bin" / name).touch()
        (keg / "bin").mkdir()
        for name in ("rattle-mac", "rattle-bootstrap"):
            (keg / "bin" / name).symlink_to("../libexec/bin/" + name)
        opt = self.tree / "opt/rattle-arm64"
        opt.parent.mkdir()
        opt.symlink_to(keg, target_is_directory=True)
        for prefix in (payload, keg, opt):
            with self.subTest(prefix=prefix):
                self.assertEqual(lesson.installed_example(prefix / "bin/rattle-mac",
                                                          prefix / "bin/rattle-bootstrap"), example)
        wrong = self.tree / "rattle-bootstrap"
        wrong.touch()
        with self.assertRaisesRegex(ValueError, "different installations"):
            lesson.installed_example(opt / "bin/rattle-mac", wrong)
        example.unlink()
        with self.assertRaisesRegex(ValueError, "missing installed example"):
            lesson.installed_example(opt / "bin/rattle-mac", opt / "bin/rattle-bootstrap")

    def test_control_changes_only_contract(self):
        lesson.check_workspace(self.workspace, self.tree)
        original = (self.workspace / "src/main.rt").read_text()
        control = (self.workspace / "control/src/main.rt").read_text()
        self.assertEqual(original, lesson.SOURCE.read_text())
        self.assertEqual(lesson.replace_once(control, lesson.FALSE, lesson.CONTRACT), original)
        for name in ("proofs/Lib.antt", "BUILD.bazel"):
            self.assertEqual((self.workspace / name).read_bytes(),
                             (self.workspace / "control" / name).read_bytes())
        with self.assertRaises(FileExistsError):
            lesson.prepare(self.workspace, self.tree)

    def test_refuse_stale_workspace(self):
        extra = self.workspace / "control/proofs/Extra.antt"
        extra.write_text("extra")
        with self.assertRaisesRegex(ValueError, "unexpected files"):
            lesson.check_workspace(self.workspace, self.tree)
        extra.unlink()
        (self.workspace / "src/main.rt").write_text("different")
        with self.assertRaisesRegex(ValueError, "changed tutorial input"):
            lesson.check_workspace(self.workspace, self.tree)

    def test_action_filters(self):
        for package in ("", "control"):
            lesson.check_graph(action_fixture(package), package)
            for index in (0, 1):
                for flag in ("--unproved", "--axiom", "--trial", "--only=combined",
                             "--unproved-module", "--no-callees"):
                    graph = action_fixture(package)
                    graph["actions"][index]["arguments"].append(flag)
                    with self.assertRaisesRegex(ValueError, "expected a checked"):
                        lesson.check_graph(graph, package)
            graph = action_fixture(package)
            graph["actions"][1]["arguments"].pop()
            with self.assertRaisesRegex(ValueError, "does not consume"):
                lesson.check_graph(graph, package)
            graph = action_fixture(package)
            graph["actions"][0]["arguments"].pop()
            with self.assertRaisesRegex(ValueError, "missing source"):
                lesson.check_graph(graph, package)
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            lesson.check_graph(action_fixture("control"), "")

    def test_failure_is_specific(self):
        diagnostic = "goal returns, line 8 : ⟦result ≡ 260⟧"
        with contextlib.redirect_stdout(io.StringIO()):
            lesson.check_rejection(1, diagnostic)
        for status, text in ((0, diagnostic), (8, diagnostic), (1, "failed to load repository"),
                             (1, diagnostic.replace("260", "261")), (1, "syntax error")):
            with self.assertRaises(ValueError):
                lesson.check_rejection(status, text)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc for a separate arithmetic control")
    def test_rust_arithmetic_control(self):
        # Remove only the two attributes and postcondition, then wrap the
        # entry point for rustc. This bypasses both Rattle and its verifier.
        text = lesson.SOURCE.read_text()
        for marker in ("#[total]", "#[unconfined]", lesson.CONTRACT):
            text = lesson.replace_once(text, marker, "")
        text = lesson.replace_once(text, "fn main()", "fn example()")
        text += """
fn main() {
    for left in 0..=255u8 {
        for right in 0..=255u8 {
            assert_eq!(u32::from(combined(left, right)), u32::from(left) + u32::from(right));
        }
    }
    assert_eq!(example(), 0);
}
"""
        for name, source, expected in (("normal", text, lesson.EXPECTED),
                ("edited", lesson.replace_once(text, "combined(250, 10)", "combined(250, 11)"),
                 lesson.EXPECTED.replace(b"260", b"261"))):
            output = self.tree / name
            subprocess.run(["rustc", "--edition=2021", "-o", output, "-"], text=True,
                           input=source, cwd=self.tree, check=True, timeout=90)
            with contextlib.redirect_stdout(io.StringIO()):
                lesson.run_check(output, expected)
                with self.assertRaisesRegex(ValueError, "unexpected program"):
                    lesson.run_check(output, b"wrong\n")


if __name__ == "__main__":
    unittest.main()
