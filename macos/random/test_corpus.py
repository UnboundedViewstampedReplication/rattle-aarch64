#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The pins, the split of refused and differing cases and the shrinking, with a stand-in toolchain."""
from pathlib import Path
import tempfile
import unittest

import corpus
import generate


class Tools:
    """Level `O3` gets the last store of a byte pair wrong; `quick` refuses futures."""

    def run(self, level, source):
        cases = [line.split('"')[1].split()[0] for line in source.splitlines() if 'println!' in line]
        if level == 'quick' and 'async fn' in source:
            return 'refused', 'error: no futures'
        wrong = level == 'O3' and 'fn bytes' in source and 'let p = bytes' in source
        return 'ran', 0, [f'{name} {int(wrong and name.startswith("small_stores"))}' for name in cases]


class Corpus(unittest.TestCase):
    def test_the_pinned_seeds_give_their_programs(self):
        self.assertEqual(corpus.PINS.read_text(encoding='utf-8'), corpus.pin_lines())

    def test_generated_accepted_and_differing_are_counted_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            report = corpus.one_seed(Tools(), 1, Path(folder), lambda line: None, set())
            saved = list(Path(folder).glob('seed1-small_stores-*-O3/case.rt'))
            text = saved[0].read_text(encoding='utf-8')
        levels = report['levels']
        self.assertEqual(report['generated'], len(generate.TOPICS) * generate.CASES_PER_TOPIC)
        self.assertEqual(levels['quick']['accepted'], report['generated'] - generate.CASES_PER_TOPIC)
        self.assertEqual(levels['baseline']['differ'], [])
        self.assertEqual(len(levels['O3']['differ']), generate.CASES_PER_TOPIC)
        self.assertEqual(len(saved), 1)
        # Shrunk to one block, which is the one that differs.
        self.assertEqual(text.count('{ let '), 1)
        self.assertIn('let p = bytes', text)

    def test_each_level_runs_its_command(self):
        """A stand-in kit whose compilers write a program that prints the words they were given."""
        script = """#!/bin/sh
if [ "$1" = --help ]; then echo 'usage: --unproved'; exit; fi
said="$*"
printf '#!/bin/sh\\necho "%s"\\n' "$said" > program; chmod +x program
"""
        with tempfile.TemporaryDirectory() as folder:
            kit = Path(folder)
            files = {
                'bin/rattle-mac': script, 'bin/rattle-baseline': script, 'compiler': script,
                'link.sh': ':\n',
                'share/rattle/host/build.py': f'COMPILER = {folder + "/compiler"!r}\n'
                                              'def roots(source): return [("case", source, ["std"])]\n',
                'share/rattle/macos/cross.py': f'LIBRARY, LINK = ["std"], {folder + "/link.sh"!r}\n'}
            for name, text in files.items():
                (kit / name).parent.mkdir(parents=True, exist_ok=True)
                (kit / name).write_text(text, encoding='utf-8')
                (kit / name).chmod(0o755)
            tools = corpus.Toolchain(kit)
            crates = [('app', [], 'fn main() {}')]
            for level, word in (('baseline', '-o program'), ('quick', '--unproved'), ('O3', '-O3')):
                kind, status, lines = tools.run(level, 'fn main() {}')
                self.assertEqual((kind, status), ('ran', 0), lines)
                self.assertIn(word, lines[0])
                self.assertEqual(tools.run_crates(level, crates, [])[0], 'ran')

    def test_an_operator_with_a_condition_is_refused(self):
        for line in ('let y = x as u8;', 'let y = a + b;', 'a += 1;', 'let y = -v;', 'let y = a / b;',
                     'let y = a >> n;', 'let y = v[i];'):
            with self.subTest(line), self.assertRaises(ValueError):
                generate.check(generate.prelude() + line)
        for seed in range(1, 41):
            generate.render(generate.cases(seed))

    def test_the_planted_fault_changes_one_instruction(self):
        movz = (0xd2800000 | corpus.LOW << 5 | 3).to_bytes(4, 'little')
        other = (0xd2800000 | corpus.OTHER << 5 | 3).to_bytes(4, 'little')
        self.assertEqual(corpus.plant(bytes(4) + movz), bytes(4) + other)
        with self.assertRaises(ValueError):
            corpus.plant(bytes(8))


if __name__ == '__main__':
    unittest.main()
