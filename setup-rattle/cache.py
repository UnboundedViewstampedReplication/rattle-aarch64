#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Key the transport. The installed driver's own dependency checks decide reuse."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def digest(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def keys(workspace, project, version, proof, sdk, arch):
    if (version, proof, arch) != ('0.4.2', 'checked', 'arm64'):
        raise ValueError('The shared cache requires 0.4.2 and checked mode on arm64')
    manifest = (workspace / project).resolve(strict=True)
    identity = str(manifest.relative_to(workspace))
    if not manifest.is_file() or manifest.suffix != '.crates':
        raise ValueError('Select a .crates project in the checked-out repository')
    # Include text and proof inputs, independent of file extension. Hash
    # contents, not timestamps. The inner driver handles absent rivals.
    names = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others',
                                     '--exclude-standard'], cwd=workspace).split(b'\0')
    files = []
    for raw in sorted(set(names) - {b''}):
        name = os.fsdecode(raw)
        path = workspace / name
        if path.is_symlink():
            files.append((name, 'link', os.readlink(path)))
        elif path.is_file():
            h = hashlib.sha256()
            with path.open('rb') as stream:
                while data := stream.read(1024 * 1024):
                    h.update(data)
            files.append((name, h.hexdigest()))
        elif path.exists():
            raise ValueError('Use a self-contained repository without submodules')
    if not any(row[0] == identity for row in files):
        raise ValueError('Manifest must be a tracked or non-ignored project input')
    # The 0.4.2 driver keys its records on absolute project source paths.
    # A moved checkout must not claim an exact hit for unusable records.
    context = [str(workspace), identity, sdk, arch, version, proof, '--prove', 'baseline', 'macos26']
    prefix = 'rattle-proof-v1-' + digest(context) + '-'
    return prefix, prefix + digest(files)


def prepare():
    env = os.environ
    prefix, key = keys(Path(env['GITHUB_WORKSPACE']).resolve(), env['RATTLE_PROJECT'],
                       env['RATTLE_VERSION'], env['RATTLE_PROOF'],
                       [subprocess.check_output(['xcrun', option], text=True).strip()
                        for option in ('--show-sdk-version', '--show-sdk-build-version')],
                       os.uname().machine)
    root = Path(env['RUNNER_TEMP']) / prefix.rstrip('-')
    # Do not accidentally reuse an existing local directory on a persistent runner.
    root.mkdir(mode=0o700)
    print(f'prefix={prefix}\nkey={key}\npath={root}')


def stats(root, log):
    names = set()
    for line in log.splitlines():
        match = re.fullmatch(r'Proof cache hit (\w+) proved by (.+)', line)
        if match and match[2] != 'packing':
            names.add(match[1])
    size = 0
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError('Refusing to save a link inside the proof store')
        if path.is_file():
            size += path.stat().st_size
    return sorted(names), size


def report():
    names, size = stats(Path(os.environ['RATTLE_PROOF_CACHE']), Path(sys.argv[2]).read_text(errors='replace'))
    print(f'proof-hits={len(names)}\ncache-bytes={size}')
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
        print(f"Rattle proof store · {size} bytes · {len(names)} reused dependencies", file=summary)
        if names:
            print('\n' + ', '.join(names), file=summary)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['prepare']:
            prepare()
        elif len(sys.argv) == 3 and sys.argv[1] == 'report':
            report()
        else:
            raise ValueError('expected prepare or report BUILD_LOG')
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'Rattle cache: {error}')
