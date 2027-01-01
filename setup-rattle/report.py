#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a trusted Mac project with 0.4.2, annotate failures and write JUnit."""
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import xml.etree.ElementTree as ET

VERDICT = 'Program MIR checked. No Mac process theorem covers the executable.'


def escape(value):
    return (str(value).replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
            .replace(',', '%2C').replace(':', '%3A'))


def local(name):
    path = Path(name).resolve()
    if path.is_file() and path.is_relative_to(Path.cwd()):
        return path.relative_to(Path.cwd())


def diagnostic(text, project):
    for line in text.splitlines():
        match = re.match(r'^\s*(?:-->\s*)?(.+?\.(?:rt|rs|antt|crates)):(\d+)(?::\d+)?', line)
        if match:
            source = local(match[1]) or local(project.parent / match[1])
            if source:
                return source, int(match[2])
    return project, None


def declaration(project, name):
    source = project
    if project.suffix == '.crates':
        rows = [line.split() for line in project.read_text().splitlines()]
        paths = [root for crate, root, *_ in (r for r in rows if len(r) >= 2)
                 if crate == name.split('::')[0]]
        source = local(project.parent / paths[0]) if len(paths) == 1 else None
    if source:
        fn = re.escape(name.split('::')[-1])
        lines = [i for i, line in enumerate(source.read_text().splitlines(), 1)
                 if re.match(r'^\s*(?:pub\s+)?fn\s+' + fn + r'\s*\(', line)]
        if len(lines) == 1:
            return source, lines[0]
    return project, None


def report(project, proof, tests, destination):
    suite = ET.Element('testsuite', name='Rattle ARM64')
    arg = shlex.quote('./' + str(project))
    how = {'build': f'rattle-mac {arg} --prove -o "$(mktemp -d)/app"',
           'test': f'rattle-mac test {arg}'}

    def case(phase, name, reason=None, where=None, ignored=False):
        node = ET.SubElement(suite, 'testcase', classname=phase, name=name)
        if ignored:
            ET.SubElement(node, 'skipped')
        elif reason:
            file, line = where
            message = f'{name}: {reason}. Reproduce with {how[phase]}'
            ET.SubElement(node, 'failure', message=reason).text = message
            at = f'file={escape(file)}' + (f',line={line}' if line else '')
            print(f'::error {at}::{escape(message)}')

    build_status, build_log = proof
    if build_status or VERDICT not in build_log.splitlines():
        issue = next((s for s in build_log.splitlines() if s.startswith('error:')),
                     f'no successful MIR verdict (exit {build_status})')
        case('build', 'Checked build', issue, diagnostic(build_log, project))
    else:
        case('build', 'Checked build')
    status, log = tests
    passed = failed = 0
    for line in log.splitlines():
        match = re.fullmatch(r'(ok|FAILED|ignored)\s+(\S+?)(?:: (.+))?', line)
        if match:
            outcome, name, reason = match.groups()
            if outcome == 'FAILED':
                failed += 1
                case('test', name, reason or 'failed', declaration(project, name))
            else:
                passed += outcome == 'ok'
                case('test', name, ignored=outcome == 'ignored')
    if not failed and (status or not passed):
        case('test', 'Test runner', f'no successful suite (exit {status})', diagnostic(log, project))
    suite.set('tests', str(len(suite)))
    suite.set('failures', str(len(suite.findall('testcase/failure'))))
    suite.set('skipped', str(len(suite.findall('testcase/skipped'))))
    ET.ElementTree(suite).write(destination, encoding='utf-8', xml_declaration=True)
    return int(suite.get('failures') != '0')


def run(*args):
    try:
        proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors='replace')
    except OSError as error:
        return 2, f'error: {error}'
    for line in proc.stdout.splitlines():
        print('  | ' + line)
    return proc.returncode, proc.stdout


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('project', type=Path)
    cli.add_argument('--junit', type=Path, required=True)
    args = cli.parse_args()
    project = local(args.project)
    if not project or project.suffix not in ('.rt', '.crates'):
        cli.error('Choose a local .rt or .crates project')
    with tempfile.TemporaryDirectory() as work:
        source = str(project.resolve())
        proof = run('rattle-mac', source, '--prove', '-o', str(Path(work) / 'app'))
        tests = run('rattle-mac', 'test', source)
        return report(project, proof, tests, args.junit)


if __name__ == '__main__':
    raise SystemExit(main())
