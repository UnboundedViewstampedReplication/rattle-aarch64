#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Install the pinned 0.4.2 Homebrew resources in a new private directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

PIN = json.loads(Path(__file__).with_name('pins.json').read_text())['ours']


def digest(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        while data := f.read(1024 * 1024):
            h.update(data)
        return h.hexdigest()


def acquire(folder, url, expected, cache):
    name = url.rsplit('/', 1)[1]
    if cache and cache.is_dir():
        for item in [cache / name, *cache.glob('*--' + name)]:
            if item.is_file() and digest(item) == expected:
                return item
    target = folder / name
    subprocess.run(['/usr/bin/curl', '--proto', '=https', '--proto-redir', '=https',
                    '-fsSL', '--max-time', '900', '-o', str(target), url], check=True)
    if digest(target) != expected:
        raise SystemExit(f'Checksum failed for {name}')
    return target


def unpack(archive, dest, binaries):
    dest.mkdir()
    subprocess.run(['/usr/bin/tar', '-xf', str(archive), '--strip-components', '1',
                    '-C', str(dest)], check=True)
    subprocess.run(['/usr/bin/shasum', '-a', '256', '-c', 'SHA256SUMS'],
                   cwd=dest, stdout=subprocess.DEVNULL, check=True)
    for binary in binaries:
        subprocess.run(['/usr/bin/codesign', '--verify', '--strict', binary],
                       cwd=dest, check=True)


def stage(tmp, cache, tools):
    formula = acquire(tmp, PIN['formula'], PIN['sha256'], cache).read_text()
    pairs = re.findall(r'url "(https://[^"]+)"\s+(?:version "[^"]+"\s+)?sha256 "([0-9a-f]{64})"', formula)
    if len(pairs) != 7:
        raise SystemExit('Unexpected formula layout')
    base, *parts, driver, proofs = [acquire(tmp, u, h, cache) for u, h in pairs]
    kit = tmp / 'kit'
    lib = kit / 'libexec'
    kit.mkdir()
    unpack(base, lib, ['bin/rattle-native', 'bin/rattle-bootstrap'])
    if (lib / 'SOURCE').read_text().strip() != PIN['source']:
        raise SystemExit('Source mismatch')
    archive = tmp / 'compiler.tar.xz'
    with archive.open('xb') as combined:
        for part in parts:
            with part.open('rb') as f:
                shutil.copyfileobj(f, combined)
    if digest(archive) != re.search(r'Checksum.new\("([0-9a-f]{64})"', formula)[1]:
        raise SystemExit('Host checksum failed')
    host = tmp / 'host'
    unpack(archive, host, ['bin/rattle-host', 'bin/antt-core'])
    for item in ['bin/rattle-host', 'bin/antt-core', 'share/rattle/library',
                 'share/rattle/logic', 'notices/antt/hosted']:
        (lib / item).parent.mkdir(parents=True, exist_ok=True)
        (host / item).rename(lib / item)
    (host / 'SHA256SUMS').rename(lib / 'HOST.sha256')
    unpack(driver, lib / 'share/rattle/host', ['rattle-emit'])
    proof_url, proof_hash = pairs[-1]
    (lib / 'share/rattle/proofs.sha256').write_text(f"{proof_hash}  {proof_url.rsplit('/', 1)[1]}\n")
    subprocess.run([tools['python3'], '-IB', lib / 'share/rattle/host/install_proofs.py',
                    proofs], check=True)
    (kit / 'bin').mkdir()
    (lib / 'tools').mkdir()
    for name, tool in tools.items():
        (lib / 'tools' / name).symlink_to(tool)
    (kit / 'bin/rattle').symlink_to('../libexec/bin/rattle-host')
    for name in ['rattle-mac', 'rattle-live', 'rattle-trace']:
        path = kit / 'bin' / name
        path.write_text("""#!/bin/sh
set -eu
root=$(CDPATH= cd -- "${0%/*}/../libexec" && pwd -P)
export PATH="$root/tools:$root/bin:$PATH"
exec "$root/bin/""" + name + '" "$@"\n')
        path.chmod(0o755)
    return kit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--cache', type=Path, default=Path.home() / 'Library/Caches/Homebrew/downloads')
    args = parser.parse_args()
    dest = args.destination.absolute()
    if platform.machine() != 'arm64' or int((platform.mac_ver()[0] or '0').split('.')[0]) < 26:
        parser.error('Use a native Apple Silicon shell on macOS 26 or newer')
    if dest.exists() or dest.is_symlink() or not dest.parent.is_dir():
        parser.error('Use a new folder name in an existing directory')
    prefix = Path(subprocess.check_output(['brew', '--prefix'], text=True).strip())
    tools = {'python3': prefix / 'opt/python@3.13/bin/python3.13', 'bash': prefix / 'opt/bash/bin/bash'}
    if not all(os.access(path, os.X_OK) for path in tools.values()):
        parser.error('Install the two dependencies with brew install bash python@3.13')
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        kit = stage(Path(scratch), args.cache, tools)
        dest.mkdir()
        for item in kit.iterdir():
            item.rename(dest / item.name)
    print(dest / 'bin/rattle-mac')


if __name__ == '__main__':
    main()
