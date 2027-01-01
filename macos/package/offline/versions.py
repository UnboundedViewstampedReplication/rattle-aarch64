#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Keep verified offline kits side by side and switch the whole prefix at once."""
import argparse
import fcntl
import os
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit


def slot(version):
    return Path(f'.rattle-{version}')


def owner(version):
    return f'Rattle ARM64 offline kit {version}\n{kit.PINS[version][1]}\n'


def owned(base, version):
    folder = base / slot(version)
    receipt = folder / 'owner'
    tree = folder / 'kit'
    if (folder.is_symlink() or tree.is_symlink() or receipt.is_symlink()
            or not tree.is_dir() or not receipt.is_file() or receipt.read_text() != owner(version)):
        raise ValueError(f'no managed {version} here')
    return tree


def active(base):
    link = base / 'current'
    if not link.is_symlink():
        if link.exists():
            raise ValueError('current is not a managed link')
        return None
    target = os.readlink(link)
    for version in kit.PINS:
        if target == str(slot(version) / 'kit'):
            owned(base, version)
            return version
    raise ValueError('current points outside the managed kits')


def update(args):
    base = args.root
    version = args.release
    folder = base / slot(version)
    link = base / 'current'
    previous = active(base)
    if args.operation == 'stage':
        if folder.is_symlink() or folder.exists():
            raise ValueError('release folder already exists')
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            stage = Path(tmp) / 'stage'
            stage.mkdir()
            kit.install(args.archive, args.sha256, stage / 'kit', version, quiet=True)
            (stage / 'owner').write_text(owner(version))
            stage.rename(folder)
        print(f'{version} staged, current still {previous or "unset"}')
        return

    tree = owned(base, version)
    if args.operation == 'remove':
        if previous == version:
            raise ValueError('select another release before removing the active one')
        if set(folder.iterdir()) != {tree, folder / 'owner'}:
            raise ValueError('unexpected files in this release folder')
        files = kit.inventory(tree, version=version)
        # Delete only the verified files and their own directories. Leave
        # any extra directories, including empty ones, entirely untouched.
        dirs = {tree / parent for name in files for parent in name.parents}
        if {p for p in tree.rglob('*') if p.is_dir()} | {tree} != dirs:
            raise ValueError('unexpected directories in this kit')
        for path in files.values():
            path.unlink()
        for directory in sorted(dirs, reverse=True):
            directory.rmdir()
        (folder / 'owner').unlink()
        folder.rmdir()
        print(f'removed {version}')
    else:
        kit.inventory(tree, version=version)
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            candidate = Path(tmp) / 'current'
            candidate.symlink_to(slot(version) / 'kit')
            candidate.replace(link)
        print(f'{previous or "unset"} -> {version}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='operation', required=True)
    for name in ('stage', 'use', 'remove'):
        command = commands.add_parser(name)
        command.add_argument('root', type=Path)
        command.add_argument('release', choices=kit.PINS)
        if name == 'stage':
            command.add_argument('archive', type=Path)
            command.add_argument('sha256')
    args = parser.parse_args()
    try:
        # Cooperating writers serialize all changes without a persistent lock file.
        fd = os.open(args.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            update(args)
        finally:
            os.close(fd)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
