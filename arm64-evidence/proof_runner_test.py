#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests of proof_runner.py, with no Bazel: `python3 -B arm64-evidence/proof_runner_test.py`."""
import unittest

import proof_runner as runner

A, B, C, LIBRARY = "//a:a_test", "//b:b_test", "//c:c_test", "//l:lib"


def record(run="r1", revision="c1", targets=(A, B), how="ran", source="clean", cached=False, fresh=True):
    return dict(run=run, revision=revision, source=source, passed=True, fresh=fresh, seconds=5,
                results={t: dict(result="PASSED", cached=cached) for t in targets},
                steps=[dict(step="theorem", target=t.removesuffix("_test"), how=how, key="k" + t, seconds=4)
                       for t in targets])


def judge(*records, origins=()):
    planned = dict(jobs=[dict(targets=[A, B])], predicted_longest_seconds=8)
    return runner.verdict("c1", planned, list(records), list(origins))


class Verdict(unittest.TestCase):
    def test_fresh(self):
        self.assertEqual(judge(record())["verdict"], "full fresh pass")

    def test_mixed_revision(self):
        got = judge(record(targets=(A,)), record("r2", "c2", (B,)))
        self.assertEqual(got["verdict"], "REFUSED")
        self.assertIn("mixed revision", got["refused"][0])

    def test_missing_job(self):
        self.assertEqual(judge(record(targets=(A,)))["refused"], [f"missing job: {B} has no result"])

    def test_library_without_a_result_line(self):
        built = dict(record(targets=(A,)), targets=[A, LIBRARY])
        planned = dict(jobs=[dict(targets=[A, LIBRARY])])
        self.assertEqual(runner.verdict("c1", planned, [built], [])["refused"], [])

    def test_stale_source(self):
        got = judge(record(source="differs"))
        self.assertIn("stale source", got["refused"][0])

    def test_reuse_is_never_full_fresh(self):
        got = judge(record("r2", how="reused"), origins=[record("r1", "c0", (A,))])
        self.assertIn("not a full fresh pass", got["verdict"])
        self.assertEqual([(r["original_run"], r["original_revision"]) for r in got["reused"]],
                         [("r1", "c0"), ("unknown", "unknown")])
        for other in (record(how="kept"), record(cached=True), record(fresh=False)):
            self.assertIn("not a full fresh pass", judge(other)["verdict"])


class Well(unittest.TestCase):
    """A run of one test and one library, as `run` records it."""
    def check(self, wanted, exit=0, result="PASSED", steps=(LIBRARY,), fresh=True, targets=(A, LIBRARY)):
        ended = dict(attempts=[dict(exit=exit)], targets=list(targets), fresh=fresh,
                     results={A: dict(result=result, cached=False)},
                     steps=[dict(step="library", target=t, how="ran") for t in steps])
        self.assertIs(runner.well(ended), wanted)

    def test_library(self):
        self.check(True)
        self.check(False, exit=1)
        self.check(False, steps=())
        self.check(True, steps=(), fresh=False)

    def test_test(self):
        self.check(False, result="FAILED")
        self.check(False, targets=(A, B, LIBRARY))


class Failures(unittest.TestCase):
    def test_kinds(self):
        output = ("ERROR: /x/BUILD:1:1: Checking the theorem of //a:a failed: (Exit 137): rattle failed\n"
                  "ERROR: /x/BUILD:2:1: Checking the contracts of //b:b failed: (Exit 1): rattle failed\n"
                  "error: expected type `x`, but this has type `y`\n")
        self.assertEqual([(f["label"], f["kind"]) for f in runner.failures(output)],
                         [("//a:a", "memory"), ("//b:b", "refused")])


class Plan(unittest.TestCase):
    def check(self, records, jobs=2):
        got = runner.plan(records, [A, B, C, A], jobs)
        self.assertEqual(sorted(t for j in got["jobs"] for t in j["targets"]), [A, B, C])
        return got

    def test_slowest_first(self):
        timed = dict(steps=[dict(step="theorem", target="//c:c", how="ran", seconds=100),
                            dict(step="theorem", target="//a:a", how="ran", seconds=10),
                            dict(step="theorem", target="//b:b", how="reused", seconds=1)])
        got = self.check([timed])
        self.assertEqual(got["jobs"][0]["targets"], [C])
        self.assertEqual(got["weighed_by"], {"ran": 2, "no timing": 0, "reused": 1})

    def test_timings_absent_or_wrong(self):
        self.check([])
        self.check([dict(steps=[dict(step="theorem", target="//a:a", how="ran", seconds="long"),
                                dict(step="theorem", target="//z:z", how="ran", seconds=-1), None])])
        self.check(["not a record"], jobs=9)


if __name__ == "__main__":
    unittest.main()
