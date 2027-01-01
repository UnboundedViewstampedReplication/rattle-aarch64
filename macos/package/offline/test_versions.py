#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise two pinned Mac releases and terminate activation just before rename."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kit
import versions


def invoke(*args, expected=0, error=''):
    p = subprocess.run([sys.executable, '-IB', HERE / 'versions.py', *args],
                       text=True, capture_output=True)
    if p.returncode != expected or error not in p.stderr:
        raise RuntimeError(f'{args}: {p.returncode} {p.stdout} {p.stderr}')
    print(p.stdout or error, end='' if p.stdout else '\n', flush=True)


def check(base, version):
    current = base / 'current'
    if versions.active(base) != version:
        raise ValueError(f'expected {version}')
    kit.inventory(current, version=version)
    subprocess.run([current / 'bin/rattle-host', '--help'], check=True, capture_output=True)
    return (kit.digest(current / 'bin/rattle-host'),
            kit.digest(current / 'share/rattle/proofs/v1/kit.json'))


def interrupt(base):
    def stop(source, dest):
        if dest == base / 'current':
            os._exit(73)
        raise ValueError('unexpected rename')

    Path.replace = stop
    sys.argv = ['versions.py', 'use', str(base), '0.4.2']
    versions.main()


def trial(base, old, new):
    project, settings = base / 'my project', base / 'settings'
    project.mkdir()
    (project / 'example').write_text('keep example')
    settings.write_text('keep settings')
    for version, archive in [('0.4.1', old), ('0.4.2', new)]:
        invoke('stage', base, version, archive, kit.digest(archive))
        if version == '0.4.1':
            invoke('use', base, version)
            original = check(base, version)
    child = subprocess.run([sys.executable, '-IB', __file__, '--stop', base])
    if child.returncode != 73 or check(base, '0.4.1') != original:
        raise ValueError('interrupted update changed the active kit')
    print('interrupted activation left the original compiler and proofs active', flush=True)
    invoke('use', base, '0.4.2')
    upgraded = check(base, '0.4.2')
    if upgraded == original:
        raise ValueError('both kits appear identical')
    invoke('remove', base, '0.4.2', expected=2, error='active one')
    invoke('use', base, '0.4.1')
    if check(base, '0.4.1') != original:
        raise ValueError('rollback changed compiler or proofs')
    extra = versions.owned(base, '0.4.2') / 'my settings'
    extra.write_text('keep')
    invoke('remove', base, '0.4.2', expected=2, error='files differ')
    if extra.read_text() != 'keep':
        raise ValueError('user file changed')
    extra.unlink()
    invoke('remove', base, '0.4.2')
    if ((base / versions.slot('0.4.2')).exists() or versions.active(base) != '0.4.1'
            or (project / 'example').read_text() != 'keep example'
            or settings.read_text() != 'keep settings'):
        raise ValueError('unexpected change after removal')
    print('rollback and removal passed', *[a[:12] for a in original + upgraded])


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('usage: test_versions.py 0.4.1.zip 0.4.2.zip')
    if sys.argv[1] == '--stop':
        interrupt(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'My Kits'
            root.mkdir()
            trial(root, *map(Path, sys.argv[1:]))
