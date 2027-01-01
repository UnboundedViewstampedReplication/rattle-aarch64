#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The second source of corpus.py: the cases that rattle/tests/random prints for one of its topics.

A topic's program is a hundred small cases over support.rt. Here a part written as `pub mod` lies in
a library crate, a `pub mod foreign..` in a crate named foreign, and every other part and case in the
program's crate, whose `main` runs the case named by its argument. rustc gets each line with a
`// twin:` comment in the spelling that the comment gives.
"""
import collections
import hashlib
from pathlib import Path
import re
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / 'rattle/tests/random'
PINS = HERE / 'upstream.tsv'
SEEDS = (1, 2)
TOPICS = ('captures', 'comparisons', 'constants', 'files', 'foreign', 'futures', 'inference', 'library',
          'lifetimes', 'macros', 'named', 'names', 'numbers', 'objects', 'opaque', 'order', 'patterns',
          'pointers', 'text', 'threads', 'values')
START = re.compile(r'^(?:pub )?mod (part|case|foreign)(\d+) \{')


def split(text):
    """The cases of one printed program, each with its parts."""
    cases = {}
    chunk = None
    for line in text.splitlines():
        found = START.match(line)
        if found:
            kind, number = found.groups()
            case = cases.setdefault(number, {'number': number, 'part': [], 'library': [], 'foreign': [], 'case': []})
            if kind == 'part' and line.startswith('pub '):
                kind = 'library'
            chunk = case[kind]
        if chunk is None:
            raise ValueError(f'text before the first case: {line}')
        chunk.append(line)
    return list(cases.values())


def project(cases, rust=False):
    """The crates of these cases: (name, dependencies, text) in build order, and which line of which
    case each of their lines is."""
    crates, lines_of = [('support', [], (SOURCE / 'support.rt').read_text(encoding='utf-8'))], {}
    names = ['support']
    for crate, kinds in (('foreign', ('foreign',)), ('library', ('library',)), ('app', ('part', 'case'))):
        lines = ['#![dialect(Rust)]']
        if crate == 'app' and 'library' in names:
            lines.append('use library::*;')
            lines += [f'use library::part{c["number"]};' for c in cases if c['library']]
        for case in cases:
            for kind in kinds:
                for index, line in enumerate(case[kind]):
                    lines.append(line)
                    lines_of[crate, len(lines)] = (case, kind, index)
        if crate != 'app' and not any(case[kind] for case in cases for kind in kinds):
            continue
        if crate == 'app':
            arms = ''.join(f' {c["number"]} => case{c["number"]}::run(),' for c in cases)
            lines.append(f'fn main() {{ match support::start() {{{arms} _ => {{}} }} support::finish(); }}')
        crates.append((crate, list(names), '\n'.join(lines) + '\n'))
        names.append(crate)
    if rust:
        crates = [(name, deps, re.sub(r'(?m)^.*// twin:[ \t]*(.*)$', r'\1',
                                      text.replace('#![dialect(Rust)]', '')))
                  for name, deps, text in crates]
    return crates, lines_of


def errors(message):
    """Each error of a compiler's message with the first place that it names."""
    found, head = [], None
    for line in message.splitlines():
        if line.startswith('error'):
            head = line
        place = re.search(r'\b(\w+)\.rt:(\d+):\d+', line)
        if head and place:
            found.append((place[1], int(place[2]), reason(head)))
            head = None
    return found


def reason(message):
    """An error's first line, without the numbers that tell one case from another."""
    first = next((line for line in message.splitlines() if line.startswith('error')), message[:120])
    return re.sub(r'\d+', 'N', first)[:160]


def repair(cases, level, message, lines_of, tally):
    """Blanks the lines that the errors name, as rattle/tests/random is meant to be used. A case whose
    line cannot stand blank is dropped. Says whether anything changed."""
    drop, changed = {}, False
    for crate, line, why in errors(message):
        if (crate, line) not in lines_of:
            continue
        case, kind, index = lines_of[crate, line]
        text = case[kind][index]
        if text and not START.match(text) and text.count('{') == text.count('}'):
            case[kind][index] = ''
            tally['blanked'][level][why] += 1
            changed = True
        elif text or not changed:
            drop[case['number']] = why
    for number, why in drop.items():
        tally['dropped'][level][why] += 1
    cases[:] = [case for case in cases if case['number'] not in drop]
    return changed or bool(drop)


LEVELS = ('rustc', 'baseline', 'quick', 'O3')


def settle(tools, cases, tally):
    """Reduces the cases until rustc and all three levels accept one and the same program, and gives
    what each printed with each of them."""
    while cases:
        printed = {}
        for level in LEVELS:
            while cases:
                crates, lines_of = project(cases, level == 'rustc')
                result = tools.run_crates(level, crates, [case['number'] for case in cases])
                if result[0] == 'ran':
                    printed[level] = result[1]
                    break
                if not repair(cases, level, result[1], lines_of, tally):
                    # No error names a line of a case: halves tell the cases apart.
                    if len(cases) == 1:
                        tally['dropped'][level][reason(result[1])] += 1
                        cases.clear()
                        break
                    half = len(cases) // 2
                    first, second = cases[:half], cases[half:]
                    one, two = settle(tools, first, tally), settle(tools, second, tally)
                    cases[:] = first + second
                    return {name: {**one.get(name, {}), **two.get(name, {})} for name in LEVELS}
                printed.clear()
            if len(printed) != LEVELS.index(level) + 1:
                break
        if len(printed) == len(LEVELS):
            return printed
    return {}


# A Rattle program on a Mac reads Linux's error numbers (../darwin/README.md). rustc's number is
# written as Linux's, in this one table, before the files cases are compared.
DARWIN_TO_LINUX = {'63': '36'}  # ENAMETOOLONG


def as_linux(result):
    """rustc's result of a files case with the error numbers that a Rattle program reads."""
    if isinstance(result, str):
        return re.sub(r'(Some\(|os error |code: )(\d+)', lambda m: m[1] + DARWIN_TO_LINUX.get(m[2], m[2]), result)
    if isinstance(result, (list, tuple)):
        return type(result)(as_linux(part) for part in result)
    return result


def program(tools, folder):
    """random_program, built with the kit."""
    output = Path(folder, 'random_program')
    subprocess.run([str(tools.kit / 'bin/rattle-mac'), str(SOURCE / 'src/main.rt'), '--quick', '-o', str(output),
                    *unproved.words(tools.kit)],
                   check=True, capture_output=True, stdin=subprocess.DEVNULL)
    return output


def printed(generator, seed, topic):
    return subprocess.run([str(generator), str(seed), topic], check=True, capture_output=True,
                          text=True, encoding='utf-8').stdout


def one_topic(tools, generator, seed, topic, out, say):
    cases = split(printed(generator, seed, topic))
    generated = len(cases)
    tally = {what: {level: collections.Counter() for level in LEVELS} for what in ('blanked', 'dropped')}
    results = settle(tools, cases, tally)
    report = {'seed': seed, 'topic': topic, 'generated': generated, 'accepted': len(cases),
              'differ': {}, **{what: {level: dict(count) for level, count in of.items() if count}
                               for what, of in tally.items()}}
    def expected(number):
        return as_linux(results['rustc'][number]) if topic == 'files' else results['rustc'][number]

    for level in LEVELS[1:]:
        differ = [c['number'] for c in cases if results[level][c['number']] != expected(c['number'])]
        report['differ'][level] = differ
        for number in differ:
            folder = out / f'upstream-{topic}-seed{seed}-case{number}-{level}'
            folder.mkdir(parents=True, exist_ok=True)
            crates, _ = project([c for c in cases if c['number'] == number])
            for name, _, text in crates:
                (folder / f'{name}.rt').write_text(text, encoding='utf-8')
            (folder / 'result.txt').write_text(
                f'rustc {results["rustc"][number]}\n{level} {results[level][number]}\n', encoding='utf-8')
            say(f'DIFFERS   {topic} seed {seed} case {number} at {level}: saved in {folder}')
    return report


def pin_lines(generator):
    return ''.join(f'{seed}\t{topic}\t{hashlib.sha256(printed(generator, seed, topic).encode()).hexdigest()}\n'
                   for seed in SEEDS for topic in TOPICS)
