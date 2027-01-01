#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Carry the installed Rattle ARM64 kit to an offline Mac."""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile

# Canonical offline inventories of 579d2d49d and 5682cfff3, including proofs.
# Each UTF-8 row is SHA256, executable bit and relative path, in Path order.
PINS = {
    '0.4.1': (8235, 'c1eb1dbee2473da65fcdae5da8e3616781703495d2df2997a0bc5f1aa539a275'),
    '0.4.2': (8244, 'b4b8daa9e11bef28760f17e22e0280e47b88293490588f218f9985ffcb89a8ab'),
}
EXAMPLE = Path(__file__).resolve().parents[1] / 'dev/test-example'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(262144):
            h.update(chunk)
    return h.hexdigest()


def inventory(root, export=False, version='0.4.2'):
    count, pin = PINS[version]
    files = {}
    for path in root.rglob('*'):
        name = path.relative_to(root)
        if export and name.parts[0] == 'tools':
            continue  # Homebrew links belong to the original machine.
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f'unexpected entry {name}')
        if path.is_file():
            files[name] = path
    if export:
        files[Path('rattle-mac')] = Path(__file__).with_name('rattle-mac')
        files[Path('tools/python3')] = Path(__file__).with_name('apple-python')
        if version != '0.4.1':
            for name in ('app.crates', 'main.rt', 'square.rt'):
                files[Path('test') / name] = EXAMPLE / name
    h = hashlib.sha256()
    for name, path in sorted(files.items()):
        h.update(f'{digest(path)} {int(bool(path.stat().st_mode & 0o111))} {name}\n'.encode())
    if len(files) != count or h.hexdigest() != pin:
        raise ValueError(f'files differ from the pinned {version} kit')
    return files


def pack(root, archive, version='0.4.2'):
    files = inventory(root, export=True, version=version)
    # Write only the pinned contents, without local owner or date information.
    with zipfile.ZipFile(archive, 'x') as out:
        for name, path in sorted(files.items()):
            info = zipfile.ZipInfo(str(name))
            info.external_attr = (stat.S_IFREG | (0o755 if path.stat().st_mode & 0o111 else 0o644)) << 16
            with path.open('rb') as src, out.open(info, 'w') as dst:
                shutil.copyfileobj(src, dst)
    print(digest(archive), archive)


def install(archive, checksum, root, version='0.4.2', quiet=False):
    if root.exists() or root.is_symlink():
        raise ValueError('choose a new destination')
    if digest(archive) != checksum:
        raise ValueError('offline archive checksum mismatch')
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        kit = Path(tmp) / 'kit'
        with zipfile.ZipFile(archive) as source:
            if len(source.infolist()) != PINS[version][0]:
                raise ValueError('wrong file count')
            for info in source.infolist():
                name = Path(info.filename)
                mode = info.external_attr >> 16
                if name.is_absolute() or '..' in name.parts or not stat.S_ISREG(mode):
                    raise ValueError(f'unexpected archive entry {name}')
                path = kit / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(info) as src, path.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
                path.chmod(0o755 if mode & 0o111 else 0o644)
        inventory(kit, version=version)
        root.mkdir()
        for item in kit.iterdir():
            item.rename(root / item.name)
    if not quiet:
        print(root / 'rattle-mac')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    export = sub.add_parser('pack')
    export.add_argument('libexec', type=Path)
    export.add_argument('archive', type=Path)
    unpack = sub.add_parser('install')
    unpack.add_argument('archive', type=Path)
    unpack.add_argument('sha256')
    unpack.add_argument('destination', type=Path)
    verify = sub.add_parser('verify')
    verify.add_argument('destination', type=Path)
    for action in (export, unpack, verify):
        action.add_argument('--release', choices=PINS, default='0.4.2')
    a = parser.parse_args()
    try:
        if a.operation == 'pack':
            pack(a.libexec, a.archive, a.release)
        elif a.operation == 'install':
            install(a.archive, a.sha256, a.destination, a.release)
        else:
            inventory(a.destination, version=a.release)
            print(f'Rattle ARM64 {a.release} verified, {PINS[a.release][0]} files')
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
