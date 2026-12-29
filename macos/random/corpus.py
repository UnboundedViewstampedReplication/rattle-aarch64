#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the programs of generate.py at three levels and with rustc, run them and compare.

usage: corpus.py run --kit KIT [--seeds 1-12] [--out DIR] [--rustc PATH]
       corpus.py run --kit KIT --upstream [--topics a,b] [--seeds 1-2]
       corpus.py plant --kit KIT [--seed 1]
       corpus.py pins [--write]

A level that refuses a program gets it in halves, down to the cases it refuses: generated cases and
accepted ones are counted apart. A case whose output differs from rustc's is shrunk block by block and saved.
`plant` is the control: it changes one instruction in each built program, which must then differ.
"""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import generate
import upstream

HERE = Path(__file__).resolve().parent
PINS = HERE / 'seeds.tsv'
PINNED = range(1, 13)
LEVELS = ('baseline', 'quick', 'O3')
# Run in the kit's own Python path: the kit has no command for its O3 level on a Mac.
O3 = '''
import subprocess, sys
from pathlib import Path
kit, source = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
sys.dont_write_bytecode = True
sys.path[:0] = [str(kit / part) for part in ('share/rattle/host', 'share/rattle/macos', 'libexec/macos')]
import build, cross
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402
crates = build.roots(source)
command = [str(build.COMPILER), 'build', '--unproved', '-O3', '--threads', '4', '--target', 'aarch64-macos',
           '--library-crates', ','.join(n for n, _, _ in crates if n in cross.LIBRARY),
           '--crate-name', crates[-1][0], '--output', 'image.s']
command += [n + '=' + ','.join([str(p), *d]) for n, p, d in crates]
subprocess.run(command, check=True, stdin=subprocess.DEVNULL)
subprocess.run(['/bin/sh', str(cross.LINK), 'image.s', 'program'], check=True)
'''


class Toolchain:
    def __init__(self, kit, rustc='rustc'):
        self.kit, self.rustc = Path(kit).resolve(), rustc

    def run(self, level, source, planted=False):
        """('ran', status, lines) of one program at one level, or ('refused', message)."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'case.rt').write_text(source, encoding='utf-8')
            mac = str(self.kit / 'bin/rattle-mac')
            # rattle-mac's own linker has a size limit; rattle-baseline links with the Apple linker.
            command = {'baseline': [str(self.kit / 'bin/rattle-baseline'), 'case.rt', '-o', 'program'],
                       'quick': [mac, 'case.rt', '--quick', '-o', 'program', *unproved.words(self.kit)],
                       'O3': [sys.executable, '-c', O3, str(self.kit), 'case.rt'],
                       'rustc': [self.rustc, '--edition', '2024', '-C', 'overflow-checks=on', '-O',
                                 'case.rt', '-o', 'program']}[level]
            built = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=600)
            if built.returncode:
                lines = (built.stderr + built.stdout).splitlines()
                first = next((n for n, line in enumerate(lines) if line.startswith('error')), 0)
                return 'refused', '\n'.join(lines[first:first + 6])
            if planted:
                program = Path(folder, 'program')
                program.write_bytes(plant(program.read_bytes()))
                subprocess.run(['codesign', '-f', '-s', '-', str(program)], check=True, capture_output=True)
            try:
                ran = subprocess.run([str(Path(folder, 'program'))], capture_output=True, text=True,
                                     timeout=60, errors='replace')
            except subprocess.TimeoutExpired:
                return 'ran', 'timeout', []
            return 'ran', ran.returncode, ran.stdout.splitlines()


    def run_crates(self, level, crates, numbers):
        """('ran', {number: what that case printed}) or ('refused', message)."""
        with tempfile.TemporaryDirectory() as folder:
            for name, _, text in crates:
                Path(folder, f'{name}.rt').write_text(text, encoding='utf-8')
            Path(folder, 'case.crates').write_text(''.join(
                f'{name} {name}.rt {" ".join(["std", *deps])}\n' for name, deps, _ in crates), encoding='utf-8')
            mac = str(self.kit / 'bin/rattle-mac')
            if level == 'rustc':
                commands = []
                for name, deps, _ in crates:
                    externs = [word for dep in deps for word in ('--extern', f'{dep}=lib{dep}.rlib')]
                    kind = ['-o', 'program'] if name == 'app' else ['--crate-type', 'rlib']
                    commands.append([self.rustc, '--edition', '2024', '-L', '.', '-C', 'overflow-checks=on', '-C', 'panic=abort', '-A',
                                     'warnings',
                                     '--crate-name', name, f'{name}.rt', *externs, *kind])
            else:
                commands = [{'baseline': [str(self.kit / 'bin/rattle-baseline'), 'case.crates', '-o', 'program'],
                             'quick': [mac, 'case.crates', '--quick', '-o', 'program',
                                       *unproved.words(self.kit)],
                             'O3': [sys.executable, '-c', O3, str(self.kit), 'case.crates']}[level]]
            for command in commands:
                built = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=600,
                                       stdin=subprocess.DEVNULL)
                if built.returncode:
                    return 'refused', built.stderr + built.stdout
            printed = {}
            for number in numbers:
                try:
                    # An empty folder of its own, for the cases that list or write files.
                    Path(folder, f'case{number}').mkdir(exist_ok=False)
                    ran = subprocess.run([str(Path(folder, 'program')), number], cwd=Path(folder, f'case{number}'),
                                         timeout=20,
                                         capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)
                    # A panic aborts: rustc's program by SIGABRT and Rattle's by SIGILL or SIGTRAP.
                    status = 'panic' if ran.returncode in (-4, -5, -6) else ran.returncode
                    printed[number] = (status, ran.stdout.splitlines())
                except subprocess.TimeoutExpired:
                    printed[number] = ('timeout', [])
            return 'ran', printed


# The multiplier of `mix`, 1099511628211, has 0x1b3 in its low 16 bits: `movz` puts them there.
MOVZ, LOW, OTHER = (0x52800000, 0xd2800000), 0x1b3, 0x1b5


def plant(image):
    """The image with every `movz` of the multiplier's low bits loading another number."""
    image, changed = bytearray(image), 0
    for at in range(0, len(image) - 3, 4):
        word = struct.unpack_from('<I', image, at)[0]
        if word & 0xffe00000 in MOVZ and (word >> 5) & 0xffff == LOW:
            struct.pack_into('<I', image, at, word ^ ((LOW ^ OTHER) << 5))
            changed += 1
    if not changed:
        raise ValueError('nothing to plant in: no instruction loads the multiplier')
    return bytes(image)


def value_of(result):
    """What one case alone printed, with how it ended."""
    return result[1:] if result[0] == 'ran' else result


def differs(tools, level, case):
    """Whether this level runs the case and prints something else than rustc."""
    source = generate.render([case])
    expected = tools.run('rustc', source)
    if expected[0] != 'ran' or expected[1] != 0:
        return None
    got = tools.run(level, source)
    if got[0] != 'ran' or value_of(got) == value_of(expected):
        return None
    return {'source': source, 'expected': value_of(expected), 'got': value_of(got)}


def shrink(tools, level, case):
    """The smallest of the case's blocks and items that still differs, and what it prints."""
    found = differs(tools, level, case)
    if not found:
        return case, None
    for part in ('blocks', 'items'):
        at = 0
        while at < len(case[part]) and (part == 'items' or len(case[part]) > 1):
            smaller = {**case, part: case[part][:at] + case[part][at + 1:]}
            still = differs(tools, level, smaller)
            if still:
                case, found = smaller, still
            else:
                at += 1
    return case, found


def outputs(tools, level, cases, refused):
    """What each accepted case prints. A refused program is built in halves: that finds the cases
    the level refuses, and serves a level whose linker cannot take all cases at once."""
    got = tools.run(level, generate.render(cases))
    if got[0] == 'ran':
        lines = got[2][:len(cases)]
        return lines + [None] * (len(cases) - len(lines))
    if len(cases) == 1:
        refused[cases[0]['name']] = got[1]
        return []
    half = len(cases) // 2
    return outputs(tools, level, cases[:half], refused) + outputs(tools, level, cases[half:], refused)


def one_seed(tools, seed, out, say, shrunk):
    cases = generate.cases(seed)
    expected = tools.run('rustc', generate.render(cases))
    if expected[0] != 'ran' or expected[1] != 0 or len(expected[2]) != len(cases):
        sys.exit(f'seed {seed}: rustc does not run the program, so the generator is at fault\n{expected[1:]}')
    want = dict(zip((case['name'] for case in cases), expected[2]))
    report = {'seed': seed, 'generated': len(cases), 'levels': {}}
    for level in LEVELS:
        refused = {}
        printed = outputs(tools, level, cases, refused)
        chosen = [case for case in cases if case['name'] not in refused]
        suspects = [case for n, case in enumerate(chosen)
                    if n >= len(printed) or printed[n] != want[case['name']]]
        failures = []
        for case in suspects:
            topic = case['name'].rsplit('-', 1)[0]
            # A block is tried alone, so that one fault does not hide another. One program is saved
            # for each topic, block and level; the other cases of that block are counted.
            alone = [(at, {**case, 'blocks': [block]}) for at, block in enumerate(case['blocks'])]
            fresh = [(at, one) for at, one in alone if (topic, at, level) not in shrunk]
            if not fresh:
                if differs(tools, level, case):
                    failures.append(case['name'])
                    say(f'differs   seed {seed} {case["name"]} at {level}: not shrunk')
                continue
            found_here = False
            for at, one in fresh:
                small, found = shrink(tools, level, one)
                if not found:
                    continue
                found_here = True
                shrunk.add((topic, at, level))
                folder = out / f'seed{seed}-{case["name"]}-block{at}-{level}'
                folder.mkdir(parents=True, exist_ok=True)
                (folder / 'case.rt').write_text(found['source'], encoding='utf-8')
                (folder / 'result.json').write_text(json.dumps(
                    {'seed': seed, 'case': case['name'], 'block': at, 'level': level,
                     'rustc': found['expected'], 'got': found['got']}, indent=1) + '\n', encoding='utf-8')
                say(f'DIFFERS   seed {seed} {case["name"]} block {at} at {level}: saved in {folder}')
            if found_here or differs(tools, level, case):
                failures.append(case['name'])
        if suspects and not failures:
            failures = [case['name'] for case in suspects[:1]]
            say(f'DIFFERS   seed {seed} at {level}: only with all cases together, from {failures[0]}')
        report['levels'][level] = {'accepted': len(chosen), 'refused': refused, 'differ': failures}
    return report


def parse_seeds(text):
    found = []
    for part in text.split(','):
        first, _, last = part.partition('-')
        found += range(int(first), int(last or first) + 1)
    return found


def pin_lines():
    return ''.join(f'{seed}\t{hashlib.sha256(generate.render(generate.cases(seed)).encode()).hexdigest()}\n'
                   for seed in PINNED)


def run_upstream(tools, args, say):
    seeds = parse_seeds(args.seeds) if args.seeds else upstream.SEEDS
    pins = upstream.PINS.read_text(encoding='utf-8').splitlines() if upstream.PINS.exists() else []
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        generator = upstream.program(tools, folder)
        for seed in seeds:
            for topic in args.topics.split(','):
                digest = hashlib.sha256(upstream.printed(generator, seed, topic).encode()).hexdigest()
                if seed in upstream.SEEDS and f'{seed}\t{topic}\t{digest}' not in pins:
                    sys.exit(f'seed {seed} no longer gives the pinned program of {topic}')
                report = upstream.one_topic(tools, generator, seed, topic, args.out.resolve(), say)
                (args.out / f'upstream-{topic}-seed{seed}.json').write_text(json.dumps(report, indent=1) + '\n',
                                                                            encoding='utf-8')
                failed += sum(map(len, report['differ'].values()))
                say(f'{topic} seed {seed}: {report["generated"]} generated, {report["accepted"]} accepted '
                    f'by rustc and all levels; differ ' + ', '.join(
                        f'{level} {len(numbers)}' for level, numbers in report['differ'].items()))
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    one = commands.add_parser('run')
    one.add_argument('--kit', required=True, type=Path)
    one.add_argument('--seeds')
    one.add_argument('--upstream', action='store_true')
    one.add_argument('--topics', default=','.join(upstream.TOPICS))
    one.add_argument('--out', type=Path, default=Path('random-results'))
    one.add_argument('--rustc', default='rustc')
    one.add_argument('--jobs', type=int, default=1)
    one = commands.add_parser('plant')
    one.add_argument('--kit', required=True, type=Path)
    one.add_argument('--seed', type=int, default=1)
    one = commands.add_parser('pins')
    one.add_argument('--write', action='store_true')
    args = parser.parse_args()
    if args.command == 'pins' and args.write:
        PINS.write_text(pin_lines(), encoding='utf-8')
        return
    if PINS.read_text(encoding='utf-8') != pin_lines():
        sys.exit(f'the pinned seeds no longer give the programs of {PINS.name}')
    if args.command == 'pins':
        print(f'{len(PINNED)} pinned seeds give their programs')
        return
    if args.command == 'plant':
        tools = Toolchain(args.kit)
        source = generate.render(generate.cases(args.seed))
        missed = 0
        for level in LEVELS:
            clean, planted = tools.run(level, source), tools.run(level, source, planted=True)
            if clean[0] != 'ran':
                sys.exit(f'{level} refuses the program\n{clean[1]}')
            seen = value_of(clean) != value_of(planted)
            missed += not seen
            print(f'{level}: the changed instruction {"is seen" if seen else "IS NOT SEEN"}', flush=True)
        sys.exit(1 if missed else 0)
    tools = Toolchain(args.kit, args.rustc)
    args.out.mkdir(parents=True, exist_ok=True)
    say = lambda line: print(line, flush=True)
    if args.upstream:
        sys.exit(run_upstream(tools, args, say))
    args.seeds = args.seeds or f'{PINNED[0]}-{PINNED[-1]}'
    reports = []
    shrunk = set()
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for report in pool.map(lambda seed: one_seed(tools, seed, args.out.resolve(), say, shrunk),
                               parse_seeds(args.seeds)):
            reports.append(report)
            say(f'seed {report["seed"]}: {report["generated"]} generated; ' + '; '.join(
                f'{level} {r["accepted"]} accepted, {len(r["differ"])} differ'
                for level, r in report['levels'].items()))
    (args.out / 'report.json').write_text(json.dumps(reports, indent=1) + '\n', encoding='utf-8')
    generated = sum(r['generated'] for r in reports)
    failed = 0
    for level in LEVELS:
        accepted = sum(r['levels'][level]['accepted'] for r in reports)
        differ = sum(len(r['levels'][level]['differ']) for r in reports)
        failed += differ
        say(f'total     {level}: {generated} generated, {accepted} accepted, {differ} differ')
    if failed:
        sys.exit(1)


if __name__ == '__main__':
    main()
