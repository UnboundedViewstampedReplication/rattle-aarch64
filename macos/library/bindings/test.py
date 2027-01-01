#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build once, then use generated names from C, C++ and Swift."""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def clients(work):
    out = work / 'output'
    flags = (out / 'link-flags').read_text().split()
    for lang in ['clang', 'clang++', 'swiftc']:
        app = work / lang
        if lang == 'swiftc':
            source = work / 'main.swift'
            source.write_text('import Numbers\nprecondition(Numbers_sum(17, 25) == 42)\n')
            link = [part for flag in flags for opt in flag.split(',')[1:] for part in ('-Xlinker', opt)]
        else:
            source = work / ('main.c' if lang == 'clang' else 'main.cpp')
            source.write_text('#include "Numbers.h"\nint main(void) { return Numbers_sum(17, 25) != 42; }\n')
            link = ['-Wall', '-Werror', *flags]
        subprocess.run(['xcrun', lang, source, '-I', out / 'include', out / 'libexports.a',
                        *link, '-o', app], check=True)
        subprocess.run([app], cwd=work, check=True)
        print(f'{lang}: 17 + 25 = 42')


def main():
    with tempfile.TemporaryDirectory(prefix='Mac bindings ') as tmp:
        work = Path(tmp).resolve()
        cmd = [sys.executable, '-IB', HERE / 'emit.py', HERE / 'example/numbers.crates',
               '--kit', Path(sys.argv[1]).resolve(), '--module', 'Numbers', '--unproved',
               '-o', work / 'output', '--export']
        bad = subprocess.run([*cmd, 'numbers::first'], capture_output=True, text=True)
        if not bad.returncode or 'numbers::first parameter 1: unsupported MIR layout' not in bad.stderr:
            raise SystemExit(f'expected a precise slice refusal: {bad.stderr}')
        print('Slice refused by function and argument before archive generation.')
        subprocess.run([*cmd, 'numbers::add=sum'], check=True)
        clients(work)


if __name__ == '__main__':
    main()
