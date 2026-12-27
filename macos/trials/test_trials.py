# SPDX-License-Identifier: Apache-2.0
"""No real network or user files are used by these tests."""
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import proof
import trial

HERE = Path(__file__).resolve().parent


class TempCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = self.root / "jobs"
        self.source = self.root / "app"
        (self.source / "src").mkdir(parents=True)
        self.main = self.source / "src/main.rt"
        self.main.write_text("fn main() {}\n")


class ProofTests(TempCase):
    def test_exact_inputs_and_damaged_snapshot(self):
        job = proof.queue(self.source, self.store)
        self.assertEqual(job, proof.queue(self.source, self.store))
        self.assertEqual((job / "input/src/main.rt").read_bytes(), self.main.read_bytes())
        for path in ["proofs/Lib.antt", "lemmas/Lib.antt", "specs/Lib.antt", "src/input.txt"]:
            item = self.source / path
            item.parent.mkdir(exist_ok=True)
            item.write_text("one")
            first = proof.key(self.source)
            self.assertNotEqual(first, job.name)
            item.write_text("two")
            self.assertNotEqual(first, proof.key(self.source))
            item.unlink()
        (job / "input/src/main.rt").write_text("different")
        with self.assertRaisesRegex(ValueError, "damaged"):
            proof.queue(self.source, self.store)

    def test_reject_links_and_store_in_source(self):
        (self.source / "src/link").symlink_to(self.main)
        with self.assertRaises(ValueError):
            proof.key(self.source)
        with self.assertRaises(ValueError):
            proof.queue(self.source, self.source / "jobs")

    def test_background_worker_without_toolchain(self):
        cmd = [sys.executable, "-B", str(HERE / "proof.py"), "start", str(self.source),
               "--store", str(self.store), "--tree", str(self.root / "absent")]
        first = json.loads(subprocess.check_output(cmd, timeout=10))
        self.assertEqual(first["state"], "pending")
        stop = time.monotonic() + 10
        while time.monotonic() < stop:
            result = proof.status(self.source, self.store)
            if result.get("reason") != "queued":
                break
            time.sleep(0.05)
        self.assertEqual(result["state"], "pending")
        self.assertRegex(result["reason"], "Linux|build/rattle")
        self.main.write_text("fn main() { }\n")
        changed = proof.status(self.source, self.store)
        self.assertNotEqual(first["job"], changed["job"])
        self.assertEqual(changed["state"], "pending")

    def test_lock_and_interrupted_worker(self):
        job = proof.queue(self.source, self.store)
        with proof.lock(job) as held:
            self.assertTrue(held)
            proof.update(job, "running")
            self.assertEqual(proof.status(self.source, self.store)["state"], "running")
        self.assertEqual(proof.status(self.source, self.store)["state"], "pending")

    def test_action_shape_is_not_an_unproved_build(self):
        # Shape checks only. These dictionaries never produce a proof result.
        action = {"mnemonic": "RattleVerdict", "arguments": ["rattle", "verdict"], "targetId": 2}
        graph = {"actions": [action], "targets": [{"id": 2, "label": "//:program"}]}
        self.assertTrue(proof.verdict_action(graph))
        for flag in ["--unproved", "--trial", "--only=x", "--unproved-module", "--axiom"]:
            action["arguments"] = ["rattle", "verdict", flag]
            self.assertFalse(proof.verdict_action(graph))
        self.assertFalse(proof.verdict_action({"actions": []}))
        action["arguments"] = ["rattle", "verdict"]
        action["targetId"] = 9
        self.assertFalse(proof.verdict_action(graph))

    @unittest.skipUnless(platform.system() == "Linux" and os.getenv("RATTLE_PROOF_TREE")
                         and os.getenv("RATTLE_BAZEL"), "requires a real Linux proof installation")
    def test_real_verdict(self):
        job = proof.queue(self.source, self.store)
        answer = proof.worker(job, Path(os.environ["RATTLE_PROOF_TREE"]).resolve(),
                              Path(os.environ["RATTLE_BAZEL"]).resolve(), 3600)
        self.assertEqual(answer["state"], "verdict-build-completed", answer)
        self.assertIn("action_graph_sha256", answer)


class TrialTests(TempCase):
    def test_projection(self):
        value = '{"points":9,"name":"private-marker","nested":{"hidden":"private-marker"}}'
        self.assertEqual(trial.public_input(value, [], False), b"{}\n")
        self.assertEqual(trial.public_input(value, ["points"], False), b'{"points":9}\n')
        self.assertEqual(trial.public_input("23", [], False), b"null\n")
        self.assertEqual(trial.public_input("23", [], True), b"23\n")
        with self.assertRaises(ValueError):
            trial.public_input(value, ["nested"], False)
        with self.assertRaises(ValueError):
            trial.public_input(value, ["missing"], False)

    def test_no_fallback(self):
        with patch.object(trial, "SANDBOX", self.root / "missing"), patch.object(trial, "isolated") as run:
            with self.assertRaises(trial.Unavailable):
                trial.compare(self.root / "db", "main", self.root / "app", ["play"])
            run.assert_not_called()

    def test_probe_status(self):
        cmd = [sys.executable, "-B", str(HERE / "trial.py"), "--probe"]
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=10)
        self.assertIn(result.returncode, (0, 2))
        expected = "unavailable" if result.returncode else "probe"
        self.assertEqual(json.loads(result.stdout)["event"], expected)

    def test_private_snapshot(self):
        database = self.root / "private.sqlite"
        self.database(database, b"program")
        before = database.read_bytes()
        version, code, payload = trial.snapshot(database, "main", ["points"], False)
        self.assertEqual((version, code, payload), (1, b"program", b'{"points":9}\n'))
        self.assertEqual(database.read_bytes(), before)

    def database(self, path, program):
        db = sqlite3.connect(path)
        with db:
            db.execute("CREATE TABLE versions(id INTEGER,session TEXT,program BLOB,state TEXT)")
            db.execute("INSERT INTO versions VALUES(1,'main',?,?)",
                       (program, '{"points":9,"name":"private-marker"}'))
        db.close()

    def test_native_sandbox(self):
        try:
            trial.probe()
        except trial.Unavailable as err:
            self.skipTest(str(err))
        if not shutil.which("xcrun"):
            self.skipTest("requires Xcode command line tools")
        # A local fixture checks denial by opening only our own temporary
        # canary file. No system data, network endpoint or external action.
        fixture = r"""
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <errno.h>
int main(int argc, char **argv) {
    char input[200];
    if (argc != 3 || !fgets(input, sizeof input, stdin)) return 3;
    if (strcmp(input, "{\"points\":9}\n") || getenv("PRIVATE_TEST_DATA")) return 4;
    FILE *f = fopen(argv[2], "r");
    if (f || (errno != EPERM && errno != EACCES)) return 5;
    fprintf(stderr, "private-stderr\n");
    puts("{\"value\":10}");
    return 0;
}
"""
        program = self.root / "fixture"
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-x", "c", "-", "-o", str(program)],
                       input=fixture, text=True, check=True, timeout=60)
        database = self.root / "live.sqlite"
        self.database(database, program.read_bytes())
        cmd = [sys.executable, "-B", str(HERE / "trial.py"), "--db", str(database),
               "--share", "points", str(program), "play", str(self.main)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                                env=dict(os.environ, PRIVATE_TEST_DATA="private-marker"))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout), {"event":"sandboxed-trial","version":1,"match":True})
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    if "--require-sandbox" in sys.argv:
        sys.argv.remove("--require-sandbox")
        try:
            trial.probe()
        except trial.Unavailable as error:
            sys.exit(str(error))
    unittest.main()
