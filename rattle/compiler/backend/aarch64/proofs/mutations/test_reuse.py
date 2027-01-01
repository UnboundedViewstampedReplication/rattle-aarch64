#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What makes a record of reuse.py stale, on a small checkout with a stand-in for Bazel. No proof
runs here."""
from pathlib import Path
import tempfile
import unittest

import reuse

MUTATIONS = [('one', 'operation', 'rattle/p/a.rt', 'add', 'sub'),
             ('one', 'operand', 'rattle/p/a.rt', 'x0', 'x1'),
             ('two', 'operation', 'rattle/q/b.rt', 'load', 'store')]
TARGETS = {'one': '//p:t', 'two': '//q:t'}
ROWS = ['one-operation', 'one-operand', 'two-operation']
FACTS = {'tool.bazel': '1', 'environment.machine': 'm', 'image': 'i'}
DAY = 86400


class Bazel:
    """Passes the unchanged text and refuses a changed one. The refusal names what it reads."""

    def __init__(self):
        self.line, self.passes, self.broken, self.seen = 7, set(), False, []

    def reaches(self, rattle, target):
        package = target[2]
        return [f'//{package}:{name}.rt' for name in ('a' if package == 'p' else 'b', 'spec')]

    def test(self, rattle, target):
        self.seen.append(sorted(f.name for f in rattle.rglob('*.rt')))
        package = target[2]
        text = (rattle / package / ('a.rt' if package == 'p' else 'b.rt')).read_text()
        if self.broken:
            return 1, 'error: no such tool\n'
        changed = [word for word in ('sub', 'x1', 'store') if word in text]
        if not changed or changed[0] in self.passes:
            return 0, ''
        return 1, (f'error: `f-{changed[0]}` has goals that its tactic doesn\'t prove\n'
                   f'    goal returns, line {self.line} : ...\n')


class Reuse(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.store = Path(folder.name, 'root'), Path(folder.name, 'store')
        for name, text in (('p/a.rt', 'add x0\n'), ('p/spec.rt', 's\n'), ('q/b.rt', 'load\n'),
                           ('q/spec.rt', 's\n'), ('p/unreached.rt', 'u\n')):
            self.put(f'rattle/{name}', text)
        self.bazel, self.time, self.runs = Bazel(), 100 * DAY, 0
        self.mutations, self.facts = list(MUTATIONS), dict(FACTS)
        self.expected = {row: {'class': 'claim', 'says': says} for row, says in
                         zip(ROWS, ('f-sub', 'f-x1', 'f-store'))}
        self.first = self.run_all()

    def put(self, path, text):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def run_all(self):
        self.runs += 1
        check = reuse.Check(self.root, self.store, self.bazel, self.facts, self.mutations, TARGETS,
                            self.expected, f'run{self.runs}', max_age=30, now=lambda: self.time,
                            say=lambda line: None)
        return check.check(ROWS)

    def stale(self):
        return self.run_all()['run now']

    def test_unchanged_is_reused_and_sampled(self):
        report = self.run_all()
        self.assertEqual(self.first['run now'], ROWS)
        self.assertEqual(report['run now'], [])
        self.assertEqual(set(report['reused'].values()), {'run1'})
        self.assertEqual({s['row'].split('-')[0] for s in report['sampled']}, {'one', 'two'})
        self.assertEqual(report['problems'], [])

    def test_the_run_sees_the_reachable_files_alone(self):
        self.assertEqual({tuple(names) for names in self.bazel.seen},
                         {('a.rt', 'spec.rt'), ('b.rt', 'spec.rt')})
        self.put('rattle/p/unreached.rt', 'changed\n')
        self.assertEqual(self.stale(), [])

    def test_a_changed_mutation_makes_its_row_stale(self):
        self.mutations[1] = ('one', 'operand', 'rattle/p/a.rt', 'x0', 'x1 ')
        self.assertEqual(self.stale(), ['one-operand'])

    def test_a_changed_expected_refusal_makes_its_row_stale(self):
        self.expected['one-operand'] = {'class': 'claim', 'says': 'returns'}
        self.assertEqual(self.stale(), ['one-operand'])

    def test_a_changed_judge_makes_every_row_stale(self):
        old, reuse.judge_digest = reuse.judge_digest, lambda: 'another'
        self.addCleanup(setattr, reuse, 'judge_digest', old)
        self.assertEqual(self.stale(), ROWS)

    def test_changed_copy_logic_makes_every_row_stale(self):
        old, reuse.copy_digest = reuse.copy_digest, lambda: 'another'
        self.addCleanup(setattr, reuse, 'copy_digest', old)
        self.assertEqual(self.stale(), ROWS)

    def test_timing_data_and_job_split_keep_the_rows(self):
        self.put('rattle/timings.json', '{"one-operation": 900}\n')
        self.time += 3600
        self.assertEqual(self.stale(), [])
        for rows in (['two-operation'], ['one-operand', 'one-operation']):
            check = reuse.Check(self.root, self.store, self.bazel, self.facts,
                                self.mutations[::-1], TARGETS, self.expected, 'split',
                                now=lambda: self.time, say=lambda line: None)
            self.assertEqual(check.check(rows)['run now'], [])

    def test_a_reachable_file_makes_the_rows_that_reach_it_stale(self):
        self.put('rattle/q/spec.rt', 'changed\n')
        self.assertEqual(self.stale(), ['two-operation'])

    def test_tool_environment_and_image_make_every_row_stale(self):
        for name in FACTS:
            self.facts[name] += '+'
            self.assertEqual(self.stale(), ROWS, name)

    def test_a_missing_record_runs(self):
        (self.store / 'records/one-operand.json').unlink()
        self.assertEqual(self.stale(), ['one-operand'])

    def test_an_expired_or_future_record_runs(self):
        self.time += 31 * DAY
        self.assertEqual(self.stale(), ROWS)
        self.time -= DAY
        self.assertEqual(self.stale(), ROWS)

    def test_a_failed_run_is_never_reused(self):
        self.bazel.broken = True
        (self.store / 'records/one-operand.json').unlink()
        self.facts['image'] = 'j'
        self.assertIn('does not pass', self.run_all()['problems'][0])
        self.assertEqual(self.stale(), ROWS)

    def test_an_ineffective_mutation_is_never_reused(self):
        self.bazel.passes.add('x1')
        (self.store / 'records/one-operand.json').unlink()
        for _ in range(2):
            report = self.run_all()
            self.assertEqual(report['run now'], ['one-operand'])
            self.assertEqual(report['problems'], ['one-operand: the changed proof passes'])

    def test_a_disagreeing_replay_fails_and_bars_the_record(self):
        record = (self.store / 'records/two-operation.json').read_text()
        self.bazel.line = 8
        report = self.run_all()
        self.assertEqual(report['totals']['disagreements'], 2)
        self.assertIn('barred', report['problems'][0])
        self.bazel.line = 7
        # Putting the old record back does not bring it back into use.
        (self.store / 'records/two-operation.json').write_text(record)
        self.assertIn('two-operation', self.stale())

    def test_the_sample_is_repeatable(self):
        rows = [f'g{n % 3}-{n}' for n in range(100)]
        chosen = reuse.sample('r', rows)
        self.assertEqual(chosen, reuse.sample('r', rows))
        self.assertNotEqual(chosen, reuse.sample('s', rows))
        self.assertEqual(len(chosen), 5)
        self.assertEqual({row.split('-')[0] for row in chosen}, {'g0', 'g1', 'g2'})


if __name__ == '__main__':
    unittest.main()
