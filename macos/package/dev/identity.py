#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Report the identity of this Mac kit. No compiler invocation or network access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def sdk_path():
    try:
        sdk = subprocess.run(['/usr/bin/xcrun', '--show-sdk-path'], text=True, capture_output=True, timeout=5)
        return sdk.stdout.strip() if sdk.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def identify(prefix):
    info = json.loads((prefix / 'BUILDINFO.json').read_text())
    problems = []
    commit = info['source']
    if not re.fullmatch('[a-f0-9]{40}', commit) or (prefix / 'SOURCE').read_text().strip() != commit:
        problems.append('SOURCE disagrees with BUILDINFO.json')
    pins = info['command_sha256']
    compiler = prefix / 'bin' / ('rattle-host' if 'rattle' in info['commands'] else 'rattle-bootstrap')
    required = {f'bin/{command}' for command in info['commands']} | {f'bin/{compiler.name}'}
    if not required.issubset(pins):
        problems.append('incomplete command hashes in BUILDINFO.json')
    for name, expected in pins.items():
        path = prefix / name
        if not path.is_file() or path.is_symlink() or digest(path) != expected:
            problems.append(f'{name} missing or changed')
    for name in info['commands']:
        found = shutil.which(name)
        if found:
            actual = Path(found).resolve()
            # Homebrew writes a public environment wrapper in the parent of libexec.
            if actual != prefix / 'bin' / name and not (
                    prefix.name == 'libexec' and actual == prefix.parent / 'bin' / name):
                problems.append(f'{name} on PATH belongs to another installation: {actual}')
    return dict(version=info['version'], commit=commit, arch=info['arch'], minimum=info['minimum'],
                sdk=sdk_path(), prefix=str(prefix), compiler=str(compiler), mixed=bool(problems),
                problems=problems)


def main():
    parser = argparse.ArgumentParser(prog='rattle --version')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    prefix = Path(__file__).resolve().parents[2]
    try:
        result = identify(prefix)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        result = dict(mixed=True, problems=[f'invalid kit metadata: {error}'])
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        if 'version' in result:
            print('Rattle ARM64 {version} ({commit})'.format(**result))
            print('Target: {arch}, macOS {minimum} or newer'.format(**result))
            print('SDK:', result['sdk'] or 'unavailable')
            print('Compiler:', result['compiler'])
        if result['mixed']:
            print('Mixed or incomplete installation:')
            for problem in result['problems']:
                print(' ', problem)
    return 2 if result['mixed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
