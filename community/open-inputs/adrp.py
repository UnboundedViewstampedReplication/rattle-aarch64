# SPDX-License-Identifier: Apache-2.0
"""Check ADRP encodings and results on Apple Silicon with the system assembler."""
import ctypes as c
import os
from pathlib import Path
import platform
import subprocess
import tempfile

CASES = [(-1048576, 0), (-1, 5), (0, 0), (1, 0), (2, 5), (1048575, 5), (-1, 31)]
VECTORS = [(offset, pages, rd) for offset in (0, 0x800, 0xffc) for pages, rd in CASES]


def encode(pages, rd):
    high, low = divmod(pages % (1 << 21), 4)
    return 0x90000000 | low << 29 | high << 5 | rd


def run(folder):
    source = ['.text']
    for i, (offset, pages, rd) in enumerate(VECTORS):
        reg = 'xzr' if rd == 31 else f'x{rd}'
        source.extend(['.p2align 12', f'.space {offset}', f'.globl _probe{i}',
                       f'_probe{i}:', f'adrp {reg}, #{pages * 4096}'])
        if rd == 5:
            source.append('mov x0, x5')
        source.append('ret')
    path = folder / 'probes.dylib'
    subprocess.run(['/usr/bin/clang', '-dynamiclib', '-x', 'assembler', '-o', path, '-'],
                   input='\n'.join(source) + '\n', text=True, check=True,
                   env=dict(os.environ, TMPDIR=str(folder)))
    lib = c.CDLL(str(path))
    print('pc_offset\tpages\trd\tword\tx0')
    for i, (offset, pages, rd) in enumerate(VECTORS):
        fn = getattr(lib, f'probe{i}')
        fn.argtypes, fn.restype = [c.c_uint64], c.c_uint64
        pc = c.cast(fn, c.c_void_p).value
        word = c.c_uint32.from_address(pc).value
        sentinel = 0x12345678abcdefff
        expected = sentinel if rd == 31 else ((pc & ~4095) + pages * 4096) % (1 << 64)
        actual = fn(sentinel)
        if (pc % 4096, word, actual) != (offset, encode(pages, rd), expected):
            raise ValueError(f'probe{i}: expected offset {offset:#x}, word {encode(pages, rd):#x}, '
                             f'x0 {expected:#x}, got {pc % 4096:#x}, {word:#x}, {actual:#x}')
        # Compare addresses locally. Report a stable byte displacement from the PC page.
        delta = 'unchanged' if rd == 31 else str(c.c_int64(actual - (pc & ~4095)).value)
        print(f'{offset:#05x}\t{pages}\t{rd}\t{word:#010x}\t{delta}')


if __name__ == '__main__':
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('Run natively on Apple Silicon with the Xcode Command Line Tools')
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
