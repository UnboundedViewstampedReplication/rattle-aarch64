#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the false versions of mutate.py, reusing each recorded refusal only while its inputs match.

usage: reuse.py [--store DIR] [--run-id ID] [--only GENERATOR-FAMILY ...] [--max-age DAYS]
                [--bazel COMMAND] [--facts COMMAND]

One record per false version, in DIR/records. Its key covers the change, the expected refusal
(expected.tsv), the code that judges a message, the files that its proof target can reach, the tools,
the environment and the runner image. A proof runs in a copy of the tree that holds the reachable
files alone. About one reused record in twenty, and at least one per generator, is run again.
"""
import argparse
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import time

import mutate

HERE = Path(__file__).resolve().parent
DEFINES = ('--define=a64_logic=on',)
# The variables of the caller that a proof run gets. No other one reaches it.
PASSED = ('PATH', 'HOME', 'USER', 'TMPDIR', 'LANG')
# Files that Bazel reads for every target, and that no query names.
ROOTS = ('MODULE.bazel', 'MODULE.bazel.lock', 'REPO.bazel', 'BUILD.bazel', '.bazelrc',
         '.bazelversion')
MARK = '.mutation-tree'


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(value).hexdigest()


class Bazel:
    """The two things asked of Bazel: what a target reaches, and whether it passes."""

    def __init__(self, command):
        self.command = shlex.split(command)

    def run(self, cwd, *arguments):
        env = {name: os.environ[name] for name in PASSED if name in os.environ}
        return subprocess.run([*self.command, *arguments], cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=3600)

    def reaches(self, rattle, target):
        # Loading a package takes the sources of all its targets, since a glob may not be empty.
        found = self.run(rattle, 'query', '--keep_going', *DEFINES,
                         f"let used = deps({target}) in kind('source file', "
                         "$used + deps(siblings($used), 1)) + buildfiles($used + siblings($used))")
        if found.returncode not in (0, 3):  # 3: some target that no proof needs does not load
            sys.exit(f'query of {target} failed\n{found.stderr[-3000:]}')
        return found.stdout.split()

    def test(self, rattle, target):
        done = self.run(rattle, 'test', *DEFINES, target)
        return done.returncode, done.stdout + done.stderr


def local_facts(rattle):
    """Tools, environment and image of this machine, as name and value."""
    def of(path):
        path = Path(path).expanduser()
        return digest(path.read_bytes()) if path.is_file() else 'absent'

    bazel = subprocess.run(['bazel', '--version'], cwd=rattle, capture_output=True, text=True,
                           check=True).stdout.strip()
    image = os.environ.get('RUNNER_IMAGE') or digest([of('/etc/os-release'),
                                                      of('/var/lib/dpkg/status')])
    return {'tool.bazel': bazel, 'tool.compiler': of(rattle / 'build/rattle'),
            'tool.python': platform.python_version(),
            'environment.machine': f'{platform.system()} {platform.machine()}',
            'environment.bazelrc': digest([of('~/.bazelrc'), of('/etc/bazel.bazelrc')]),
            'image': image}


def locked(root, lock):
    """The files of the x86 model that a lock lists."""
    return [f'x86-model/{line.partition("  ")[2]}' for line in
            (root / lock).read_text(encoding='utf-8').splitlines()]


# A repository rule may read folders far from its own: no query names them. By the rule's package, the
# folders from the root of the checkout.
BACKEND = 'rattle/compiler/backend'
TREES = {
    # antt_src makes the checker from antt's crates and kernels.
    'bazel': ('antt/crates', 'antt/kernels'),
    'compiler/backend/aarch64/model/a64-linux': (
        f'{BACKEND}/aarch64/proofs/refinement', f'{BACKEND}/refinement/x86', f'{BACKEND}/refinement/linux',
        f'{BACKEND}/refinement/model/words', f'{BACKEND}/refinement/model/process',
        f'{BACKEND}/refinement/model/source'),
}


def paths_of(root, labels):
    """The files of the checkout behind a query's labels. Other repositories are tools: the module
    lock and Cargo.lock pin them."""
    found = {f'rattle/{name}' for name in ROOTS if (root / 'rattle' / name).is_file()}
    models = {'call_table': 'rattle/logic/linux/table/model.lock',
              'x86_model': 'rattle/compiler/backend/refinement/model/source/model.lock'}
    # The repository rules of the module are read before any target, and no query names them. A rule
    # may read a file in a folder below its own.
    module = root / 'rattle/MODULE.bazel'
    if module.is_file():
        for package in re.findall(r'use_repo_rule\("//([^:"]*):', module.read_text(encoding='utf-8')):
            for tree in (f'rattle/{package}', *TREES.get(package, ())):
                found.update(file.relative_to(root).as_posix() for file in (root / tree).rglob('*')
                             if file.is_file())
            if package == 'bazel':
                found.update(f'antt/{file.name}' for file in (root / 'antt').glob('*') if file.is_file())
    for label in labels:
        repository, _, rest = label.partition('//')
        package, _, name = rest.partition(':')
        path = f'{package}/{name}' if package else name
        repository = repository.lstrip('@')
        if repository == '':
            if path != 'build/rattle':  # the compiler is a tool, not a file of the checkout
                found.add(f'rattle/{path}')
        elif repository == 'antt_src':
            if (root / 'antt' / path).exists():
                found.add(f'antt/{path}')
        elif repository in models:
            found.add(models[repository])
            found.update(locked(root, models[repository]))
    return sorted(found)


def manifest(root, paths):
    """Each file's digest and each link on the way to it, by path from the root."""
    entries, todo = {}, list(paths)
    while todo:
        parts = todo.pop().split('/')
        for n in range(1, len(parts) + 1):
            here = '/'.join(parts[:n])
            if (root / here).is_symlink():
                target = os.readlink(root / here)
                entries[here] = ['link', target]
                below = os.path.normpath(os.path.join(os.path.dirname(here), target, *parts[n:]))
                if below.startswith(('..', '/')):
                    sys.exit(f'{here} points outside the checkout')
                todo.append(below)
                break
        else:
            path = root / '/'.join(parts)
            if not path.is_file():
                sys.exit(f'{path} is reached and is not a file')
            entries['/'.join(parts)] = ['file', digest(path.read_bytes()),
                                        os.access(path, os.X_OK)]
    return entries


def export(root, tree, entries, compiler=True):
    """Makes tree hold the files of entries and no other source file."""
    if tree.exists() and any(tree.iterdir()) and not (tree / MARK).exists():
        sys.exit(f'{tree} is not a tree of this command')
    tree.mkdir(parents=True, exist_ok=True)
    (tree / MARK).touch()
    for folder, folders, files in os.walk(tree):
        links = [name for name in folders if os.path.islink(os.path.join(folder, name))]
        folders[:] = [name for name in folders
                      if name not in links and not name.startswith('bazel-')]
        for name in [*files, *links]:
            path = Path(folder, name)
            relative = path.relative_to(tree).as_posix()
            if relative not in entries and relative not in (MARK, 'rattle/build/rattle') \
                    and not name.startswith('bazel-'):
                path.unlink()
    for relative, entry in entries.items():
        path = tree / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if entry[0] == 'link':
            if not (path.is_symlink() and os.readlink(path) == entry[1]):
                path.unlink(missing_ok=True)
                path.symlink_to(entry[1])
        else:
            data = (root / relative).read_bytes()
            if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
                path.unlink(missing_ok=True)
                path.write_bytes(data)
                path.chmod(0o755 if entry[2] else 0o644)
    built = root / 'rattle/build/rattle'
    if compiler and built.is_file():
        (tree / 'rattle/build').mkdir(parents=True, exist_ok=True)
        place = tree / 'rattle/build/rattle'
        if not place.is_file() or place.read_bytes() != built.read_bytes():
            place.write_bytes(built.read_bytes())
            place.chmod(0o755)


def refusal(out):
    """What a refusal says, what claim it is at and where."""
    message = mutate.said(out)
    declared = re.search(r'^error[^\n]*?`([^`]+)`', out, re.M)
    goals = re.findall(r'^\s+goal ([\w-]+), line (\d+)', out, re.M)
    places = re.findall(r'([\w./-]+\.(?:rt|antt)):(\d+)', message)
    return {'class': mutate.classify(out), 'message': message,
            'claim': [declared.group(1) if declared else '', *sorted({g for g, _ in goals})],
            'place': sorted({f'goal line {n}' for _, n in goals}
                            | {f'{Path(f).name}:{n}' for f, n in places})}


def judge_digest():
    return digest([inspect.getsource(part)
                   for part in (mutate.classify, mutate.said, refusal, effective)])


def copy_digest():
    """The code that finds, lists and copies the files that a run sees."""
    return digest([MARK, ROOTS, *[inspect.getsource(part) for part in
                                  (Bazel.run, Bazel.reaches, locked, paths_of, manifest, export)]])


def expected_refusals(path):
    rows = [line.split('\t') for line in path.read_text(encoding='utf-8').splitlines()[1:]]
    return {row: {'class': kind, 'says': says} for row, kind, says in rows}


def effective(row, want, status, got):
    """Why this run is no refusal as expected, or None if it is one."""
    if not status:
        return 'the changed proof passes'
    if want is None:
        return f'no expected refusal is declared for it; the message: {got["message"]}'
    if got['class'] != want['class'] or want['says'] not in got['message']:
        return f'not the expected refusal: {got["class"]}: {got["message"]}'
    return None


def why_not(record, key, barred, now, max_age):
    """Why a record cannot be reused, or None."""
    if record is None:
        return 'missing'
    if record.get('status') != 'refused':
        return f'its status is {record.get("status")}'
    if record.get('key') != key or digest(record.get('parts')) != key:
        return 'key'
    if digest(record) in barred:
        return 'barred'
    age = (now - record['run']['time']) / 86400
    if not 0 <= age <= max_age:
        return f'expired, {age:.0f} days old'
    return None


def sample(run_id, rows):
    """About one row in twenty and at least one per generator, in an order that the run id fixes."""
    order = sorted(rows, key=lambda row: digest([run_id, row]))
    chosen = {}
    for row in order:
        chosen.setdefault(row.rsplit('-', 1)[0], row)
    rest = [row for row in order if row not in chosen.values()]
    return sorted([*chosen.values(),
                   *rest[:max(0, math.ceil(len(rows) / 20) - len(chosen))]])


class Check:
    def __init__(self, root, store, bazel, facts, mutations, targets, expected, run_id,
                 max_age=30, now=time.time, say=print):
        self.root, self.store, self.bazel, self.facts = root, store, bazel, facts
        self.rows = {f'{m[0]}-{m[1]}': m for m in mutations}
        self.targets, self.expected, self.run_id = targets, expected, run_id
        self.max_age, self.now, self.say = max_age, now, say
        self.tree = store / 'tree'
        self.controls, self.reached = {}, {}

    def inputs(self, target):
        if target not in self.reached:
            labels = self.bazel.reaches(self.root / 'rattle', target)
            self.reached[target] = manifest(self.root, paths_of(self.root, labels))
        return self.reached[target]

    def parts(self, row):
        generator, family, path, old, new = self.rows[row]
        target = self.targets[generator]
        facts = self.facts
        return {'mutation': digest([path, old, new]),
                'expected': digest(self.expected.get(row)),
                'judge': judge_digest(),
                'files': digest([target, self.inputs(target)]),
                'copy': copy_digest(),
                'tools': digest({k: v for k, v in facts.items() if k.startswith('tool.')}),
                'environment': digest([DEFINES, PASSED, {k: v for k, v in facts.items()
                                                         if k.startswith('environment.')}]),
                'image': digest(facts['image'])}

    def execute(self, row):
        """Runs one false version. Returns its status, the reason and the refusal."""
        generator, family, path, old, new = self.rows[row]
        target = self.targets[generator]
        entries = self.inputs(target)
        export(self.root, self.tree, entries)
        if target not in self.controls:
            status, out = self.bazel.test(self.tree / 'rattle', target)
            self.controls[target] = None if not status else out[-3000:]
            self.say(f'control   {generator}: unchanged, {"FAILS" if status else "passes"}')
        if self.controls[target] is not None:
            return 'failed', f'the unchanged target does not pass\n{self.controls[target]}', None
        if path not in entries:
            return 'ineffective', f'{target} does not reach {path}', None
        file = self.tree / path
        text = file.read_text(encoding='utf-8')
        if old == new or text.count(old) != 1:
            return 'ineffective', f'the text is {text.count(old)} times in {path}', None
        line = text[:text.index(old)].count('\n') + 1
        try:
            file.write_text(text.replace(old, new), encoding='utf-8')
            status, out = self.bazel.test(self.tree / 'rattle', target)
        finally:
            file.write_text(text, encoding='utf-8')
        got = refusal(out) if status else None
        if got:
            got['place'] = [f'{path}:{line}', *got['place']]
        why = effective(row, self.expected.get(row), status, got)
        return ('failed' if why else 'refused'), why, got

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_suffix('.new')
        fresh.write_text(json.dumps(value, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        fresh.replace(path)

    def read(self, path, default=None):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def fresh(self, row, parts):
        status, why, got = self.execute(row)
        record = {'row': row, 'status': status, 'why': why, 'refusal': got, 'parts': parts,
                  'key': digest(parts), 'run': {'id': self.run_id, 'time': self.now()}}
        self.write(self.store / f'records/{row}.json', record)
        return record

    def check(self, rows):
        """Reuses or runs each row, then replays the sample. Returns the report."""
        barred = set(self.read(self.store / 'barred.json', []))
        reused, ran, problems = {}, [], []
        for row in rows:
            parts = self.parts(row)
            old = self.read(self.store / f'records/{row}.json')
            reason = why_not(old, digest(parts), barred, self.now(), self.max_age)
            if reason == 'key':
                changed = [k for k, v in parts.items() if (old.get('parts') or {}).get(k) != v]
                reason = 'changed: ' + ', '.join(changed or ['the record itself'])
            if reason is None:
                reused[row] = old
                self.say(f'reused    {row}: from run {old["run"]["id"]}')
                continue
            record = self.fresh(row, parts)
            ran.append(row)
            self.say(f'run       {row} ({reason}): {record["status"]}')
            if record['status'] != 'refused':
                problems.append(f'{row}: {record["why"]}')

        sampled = []
        for row in sample(self.run_id, list(reused)):
            old = reused[row]
            status, why, got = self.execute(row)
            differs = [name for name in ('class', 'message', 'claim', 'place')
                       if status != 'refused' or got[name] != old['refusal'][name]]
            entry = {'row': row, 'source run': old['run']['id'],
                     'age in days': round((self.now() - old['run']['time']) / 86400, 2),
                     'agrees': not differs}
            sampled.append(entry)
            self.say(f'replayed  {row}: from run {entry["source run"]}, '
                     f'{entry["age in days"]} days old, {"agrees" if not differs else "DISAGREES"}')
            if differs:
                barred.add(digest(old))
                self.write(self.store / 'barred.json', sorted(barred))
                problems.append(f'{row}: the replay disagrees with run {old["run"]["id"]} in '
                                f'{", ".join(differs)}; that record is barred. '
                                f'Now: {why or got["message"]}. Then: {old["refusal"]["message"]}')

        report = {'run': self.run_id, 'rows': len(rows), 'run now': ran,
                  'reused': {row: old['run']['id'] for row, old in reused.items()},
                  'sampled': sampled, 'problems': problems}
        report['totals'] = {'rows': len(rows), 'run now': len(ran), 'reused': len(reused),
                            'sampled': len(sampled),
                            'disagreements': sum(not s['agrees'] for s in sampled),
                            'problems': len(problems)}
        self.write(self.store / f'reports/{self.run_id}.json', report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store', type=Path,
                        default=Path.home() / '.cache/rattle-mutations',
                        help='records, reports and the copied tree; outside the checkout')
    parser.add_argument('--run-id', default=time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()))
    parser.add_argument('--only', nargs='*', help='run these, as GENERATOR-FAMILY')
    parser.add_argument('--max-age', type=float, default=30, help='days')
    parser.add_argument('--bazel', default='bazel')
    parser.add_argument('--facts', help='a command that prints "name value" lines for the tools, '
                        'environment and image of where the proofs run')
    args = parser.parse_args()
    if args.facts:
        out = subprocess.run(shlex.split(args.facts), capture_output=True, text=True,
                             check=True).stdout
        facts = dict(line.split(' ', 1) for line in out.splitlines() if line)
    else:
        facts = local_facts(mutate.RATTLE)
    check = Check(mutate.ROOT, args.store.resolve(), Bazel(args.bazel), facts, mutate.MUTATIONS,
                  mutate.TARGETS, expected_refusals(HERE / 'expected.tsv'), args.run_id,
                  args.max_age, say=lambda line: print(line, flush=True))
    rows = [row for row in check.rows if args.only is None or row in args.only]
    if not rows or set(args.only or []) - set(check.rows):
        parser.error(f'the rows are: {" ".join(check.rows)}')
    report = check.check(rows)
    print('totals    ' + ', '.join(f'{v} {k}' for k, v in report['totals'].items()))
    print(f'report    {check.store}/reports/{args.run_id}.json')
    if report['problems']:
        sys.exit('\n' + '\n'.join(report['problems']))


if __name__ == '__main__':
    main()
