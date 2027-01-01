#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a trusted project with the pinned 0.4.2 driver, without proof reuse."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def control(kit):
    # Use the release's empty-prelude fixture. A missing tool or syntax
    # error must never count as a rejected postcondition.
    script = HERE.parent / 'macos/package/dev/host/control.py'
    with tempfile.TemporaryDirectory() as work:
        status, log = report.run(kit / 'tools/python3', '-IB', script, kit, '--negative', work)
        return (status == 1 and 'goal returns' in log and 'result = 8' in log
                and not (Path(work) / 'checked').exists())


def check(kit, project, dest):
    if os.environ.get('RATTLE_PROOF_CACHE') != 'off':
        raise ValueError('Set RATTLE_PROOF_CACHE=off for the release check')
    driver = kit.parent / 'bin/rattle-mac'
    xml = dest / 'rattle-junit.xml'
    receipt = {
        'commit': os.environ['GITHUB_SHA'],
        'project': str(project),
        'entry_sha256': digest(project),
        'kit': '0.4.2',
        'compiler_sha256': digest(kit / 'bin/rattle-host'),
        'proof_cache': 'off',
        'limits': {
            'executable': 'The program verdict covers MIR only.',
            'tests': 'The test command builds a separate unproved program for the last crate.',
            'control': 'The false postcondition uses a minimal prelude.',
        },
    }
    rejected = control(kit)
    receipt['rejected_false_contract'] = rejected
    source = str(project.resolve())
    with tempfile.TemporaryDirectory() as work:
        output = Path(work) / 'app'
        status, log = report.run(driver, source, '--prove', '-o', output)
        if not status and (not output.is_file() or 'Proof cache hit ' in log):
            status, log = 1, 'error: missing output or unexpected cache reuse'
        if not status and report.VERDICT in log.splitlines():
            receipt['output_sha256'] = digest(output)
    tests = report.run(driver, 'test', source)
    report.report(project, (status, log), tests, xml)
    suite = ET.parse(xml).getroot()
    case = ET.SubElement(suite, 'testcase', classname='control', name='Reject false postcondition')
    if not rejected:
        ET.SubElement(case, 'failure', message='False contract rejection was not established')
        print('::error::Expected a failed proof for result = 8 with no executable')
    failures = len(suite.findall('testcase/failure'))
    suite.set('tests', str(len(suite)))
    suite.set('failures', str(failures))
    for node in suite.findall('testcase/skipped'):
        node.set('message', 'The test runner marked this test ignored')
    ET.ElementTree(suite).write(xml, encoding='utf-8', xml_declaration=True)
    receipt['junit_sha256'] = digest(xml)
    receipt['counts'] = {k: int(suite.get(k)) for k in ('tests', 'failures', 'skipped')}
    (dest / 'rattle-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return int(bool(failures))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--kit', type=Path, required=True)
    cli.add_argument('--dest', type=Path, required=True)
    cli.add_argument('project', type=Path)
    args = cli.parse_args()
    project = report.local(args.project)
    if not project or project.suffix not in ('.rt', '.crates'):
        cli.error('Choose a local .rt or .crates project')
    raise SystemExit(check(args.kit.resolve(), project, args.dest))
