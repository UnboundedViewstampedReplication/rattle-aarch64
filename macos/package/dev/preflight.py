#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a development kit before the baseline doctor's runtime probe."""
import json
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import identity


def records(share):
    """Check presence only. Only a build validates the contents against its inputs."""
    root = share / 'proofs/v1'
    files = json.loads((root / 'kit.json').read_text())['files']
    if not any(name.endswith('/record.json') for name in files):
        raise ValueError('empty record list')
    for name in files:
        if Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError('invalid proof path')
        path = root / (name if name.endswith('/record.json') else name + '.z')
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f'missing proof file {path}')
    return sum(files.values())


def preflight(prefix, shell_arch):
    info = identity.identify(prefix)
    issues = []
    report = dict(issues=issues, version=info['version'], runtime_probe='skipped')
    share = prefix / 'share/rattle'
    others = [p for p in info['problems'] if ' on PATH ' in p]
    if others:
        report['conflicts'] = others
        paths = shlex.quote(f"{prefix}/bin:{prefix}/tools")
        issues.append(f'Use this kit first in this shell. Run this command.\nexport PATH={paths}:"$PATH"')
    for problem in info['problems']:
        if problem not in others:
            issues.append(f'{problem}. Restore a single release. For Homebrew run brew reinstall parasxos/tap/rattle-arm64.')
    if shell_arch != 'arm64' or platform.machine() != 'arm64':
        issues.append('Intel or Rosetta session. On Apple Silicon run /usr/bin/arch -arm64 /bin/zsh -l and use a native Python.')
    if not info['sdk'] or not Path(info['sdk']).is_dir() or not shutil.which('xcrun'):
        issues.append('Missing macOS SDK or xcrun. Check xcode-select -p and DEVELOPER_DIR. For missing tools run xcode-select --install.')
    if (share / 'host/build.py').is_file():
        try:
            needed = records(share)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            report['proof_records'] = 'missing or incomplete'
            listed = share / 'proofs.sha256'
            remedy = 'Add --prove to a build to check the libraries locally.'
            if listed.is_file():
                fields = listed.read_text().split()
                if len(fields) >= 2:
                    remedy = f'With the matching release archive run rattle-mac --install-proofs {shlex.quote(fields[1])}.'
            issues.append(f'Missing library proof records ({error}). {remedy}')
        else:
            report['proof_records'] = 'present'
            tmp = tempfile.gettempdir()
            free = shutil.disk_usage(tmp).free
            report.update(proof_bytes_unpacked=needed, temp_dir=tmp, temp_bytes_free=free)
            if free < needed:
                report['disk_warning'] = (f'Less room than the full unpacked library records ({needed} bytes). '
                                          'Set TMPDIR to a writable volume with more room before a checked build.')
    return report


def main():
    prefix = Path(__file__).resolve().parents[2]
    try:
        report = preflight(prefix, sys.argv[1])
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        report = dict(issues=[f'Cannot inspect the installation ({error}). Restore a complete kit.'],
                      runtime_probe='skipped')
    if report['issues']:
        for issue in report['issues']:
            print(issue, file=sys.stderr)
        print(json.dumps(report, sort_keys=True))
        return 2
    # Keep the existing toolchain, signatures, linker and runtime checks.
    probe = subprocess.run([prefix / 'bin/rattle-baseline', '--doctor'], text=True, capture_output=True)
    if probe.returncode:
        report.update(runtime_probe='failed', issues=[probe.stderr.strip()])
        if 'xcrun' in probe.stderr or 'missing executable' in probe.stderr:
            report['repair'] = 'Check xcrun --find clang and xcrun --find ld. For missing tools run xcode-select --install.'
        print(probe.stderr, file=sys.stderr, end='')
    else:
        report.update(json.loads(probe.stdout))
    print(json.dumps(report, sort_keys=True))
    return probe.returncode


if __name__ == '__main__':
    raise SystemExit(main())
