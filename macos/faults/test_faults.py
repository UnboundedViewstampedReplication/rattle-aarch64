#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Controls for the fault check. They need no Rattle compiler."""
import copy
import difflib
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import check

REPORT = """\
error: `case-add` has goals that its tactic doesn't prove
    goal overflow_add-result, line 2 : (args.a + args.b) < (2 ^ 8)
      -- The hypotheses hold, and the goal fails, at `known.args.a` = `255`, `known.args.b` = `1`
"""


def stopped(name, stage, column):
    """What the check records for a stage, in the words of its tables."""
    said, rust_said, *goals = check.WHY[name]
    said = rust_said if column in check.RUST else said
    if stage == "C":
        return {"refused": f"error: {said}"}
    if stage == "P":
        return {"refused at": "theorem", "reason": "error: a goal", "goals": [[goals[column[0] == "dialect"], "P"]]}
    if stage == "R":
        return {"ran": f"exit 101: {said}" if column in check.RUST else f"signal 4: panicked: {said}"}
    return {"ran": "exit 44"}


def record():
    """A run in which everything is as the tables of the check say."""
    cases = {}
    for name in check.CASES:
        stages = dict(zip(check.COLUMNS, check.CAUGHT[name]))
        right = {"ran": f"exit {check.RIGHT[name]}"}
        faulty = {it: stopped(name, stages[it], it) for it in check.RUST}
        repaired = dict.fromkeys(check.RUST, right)
        for dialect in check.DIALECTS:
            safe = stages[dialect, "safe"]
            built = stopped(name, safe if safe in "CR" else "-", (dialect, "safe"))
            faulty[dialect] = {"unproved": dict.fromkeys(check.LEVELS, built),
                               "proofs": {it: stopped(name, stages[dialect, it], (dialect, it))
                                          for it in check.PROMISES if safe != "C"}}
            repaired[dialect] = {"unproved": dict.fromkeys(check.LEVELS, right),
                                 "proofs": dict.fromkeys(check.PROMISES, right)}
            for made in (faulty, repaired):
                made[dialect]["unanswered"] = {"refused at": "theorem", "reason": f"error: {check.RAW}", "goals": []}
        cases[name] = {"repaired": repaired, "faulty": faulty}
    return cases


class Controls(unittest.TestCase):
    def test_driver_capabilities(self):
        build = SimpleNamespace()
        proof = SimpleNamespace(verify=lambda compiler, share, crates, work: None)
        with self.assertRaisesRegex(SystemExit, r"projects=.*build.EMITTER.*parasxos/tap/rattle-arm64"):
            check.check_driver(build, proof)
        proof.verify = lambda compiler, share, crates, work, *, projects: None
        with tempfile.TemporaryDirectory() as work:
            build.EMITTER = Path(work) / "rattle-emit"
            build.EMITTER.touch(mode=0o600)
            with self.assertRaisesRegex(SystemExit, "executable build.EMITTER"):
                check.check_driver(build, proof)
            build.EMITTER.chmod(0o700)
            check.check_driver(build, proof)

    def test_a_repair_changes_one_place(self):
        for version in ("faulty", "repaired"):
            self.assertEqual({it.stem for it in (check.HERE / version).iterdir()}, set(check.CASES))
        for name in check.CASES:
            lines = [(check.HERE / it / f"{name}.rs").read_text().splitlines() for it in ("faulty", "repaired")]
            edits = [it for it in difflib.SequenceMatcher(None, *lines, False).get_opcodes() if it[0] != "equal"]
            self.assertLessEqual(max(it[2] for it in edits) - min(it[1] for it in edits), 3, name)

    def test_reports_are_read(self):
        self.assertEqual(check.goals(REPORT), [("overflow_add-result", "(args.a + args.b) < (2 ^ 8)")])
        self.assertEqual(check.first_error(REPORT), "error: `case-add` has goals that its tactic doesn't prove")
        self.assertEqual(check.ending("exit 101", "\nthread 'main' (7) panicked at case.rs:2:5:\nno\nnote: more\n"),
                         "exit 101: no")

    def test_the_proof_by_hand_follows_the_program(self):
        repaired, faulty = (check.answers("dangling", it).splitlines() for it in ("repaired", "faulty"))
        self.assertEqual(sorted(repaired), sorted(faulty))
        at = next(i for i, line in enumerate(faulty) if line.split()[:1] == ["loading"])
        self.assertEqual(faulty[at - 1].split()[0], "releasing")
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "Lib.antt"
            path.write_text("\n".join(faulty), encoding="utf-8")
            self.assertEqual(check.by_hand(f"error: no\n --> {path}:{at + 1}:35\n", path)[0][0], "loading")
            self.assertEqual(check.by_hand("error: no\n", path), [])

    def test_every_difference_is_reported(self):
        self.assertEqual(check.judge(record()), [])

        def change(name, edit, reason):
            wrong = copy.deepcopy(record())
            edit(wrong[name]["faulty"], wrong[name]["repaired"])
            self.assertRegex("\n".join(check.judge(wrong)), reason)

        passed = {"ran": "exit 44"}
        change("add", lambda bad, good: bad["plain"]["proofs"].update(safe=passed), "add is caught at -P")
        change("add", lambda bad, good: bad["plain"]["proofs"]["safe"].update(goals=[["other", ""]]), "another reason")
        change("add", lambda bad, good: bad["plain"]["proofs"]["safe"].update(goals=[]), "another reason")
        change("add", lambda bad, good: bad["dialect"]["proofs"].update(safe={"ran": "signal 4"}), "another reason")
        change("add", lambda bad, good: bad["dialect"]["unproved"].update(o3=passed), "o3 gives .*exit 44")
        change("add", lambda bad, good: bad.update({"rust release": {"ran": "exit 101: a panic"}}), "caught at PPRPRR")
        change("scope", lambda bad, good: bad.update({"rust debug": {"refused": "error: other"}}), "another reason")
        change("add", lambda bad, good: good["plain"]["unproved"].update(o3=passed), "repaired add, plain, o3")
        change("add", lambda bad, good: good["dialect"]["proofs"].pop("safe"), "repaired add, dialect, safe: None")
        change("dangling", lambda bad, good: good["plain"].update(unanswered=passed), "should not reach a raw pointer")
        with self.assertRaisesRegex(ValueError, "don't agree"):
            change("add", lambda bad, good: bad["plain"]["unproved"].update(o3={"refused": "error"}), "")

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_rustc(self):
        with tempfile.TemporaryDirectory() as work:
            for name in check.CASES:
                found = {it: check.rust(Path(work) / f"{name}-{it}", name, it) for it in ("repaired", "faulty")}
                self.assertEqual(found["repaired"], {it: {"ran": f"exit {check.RIGHT[name]}"} for it in check.RUST})
                for column, stage in zip(check.RUST, check.CAUGHT[name][-2:]):
                    found_at, reason = check.caught(found["faulty"], column)
                    self.assertEqual(found_at, stage, name)
                    self.assertIn(check.WHY[name][1] if stage != "-" else "", reason)


if __name__ == "__main__":
    unittest.main()
