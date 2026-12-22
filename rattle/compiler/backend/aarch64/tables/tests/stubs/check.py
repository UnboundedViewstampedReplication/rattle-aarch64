#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Checks that the listings of `specs/Stubs.antt` are the two routines of `src/stubs.rt`.

    check.py MOUNTED_TABLES [BINARY]

MOUNTED_TABLES is the folder of the `tables` project that `virtual/check.sh prepare` writes
(`$CHECK_DIR/mounts/tables`). There are two tests, and both have to pass:

- source: each listing is written out again from `stubs.rt`, and AnTT proves it equal to the spec's by
  `refl`;
- binary, with BINARY, which is any AArch64 executable that the compiler linked and so has
  `_table_read_variant` and `_table_write_tag` (`build/rattle` is one): a module of AnTT lays out the
  spec's lines, takes each word from `encode`, and the bytes are those of the symbol.

Set ANTT for another antt.
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

TABLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../..')

MODULE = '''from Prim.Native.Nat use suc, zero, ℕ, ◌%◌, ◌+◌, ◌-◌, ◌^◌
from Rattle.a64_assembler.specs.Assembler use opposite
from Rattle.a64_assembler.specs.Encoding use encode
from Rattle.a64_assembler.types use
    Branch, BranchIf, BranchIfNonzero, BranchIfZero, Relative,
    instruction-RelativeOp as RelativeOp
from Rattle.table_listings.types use Bind, Emit, Goto, Line as Listed, Refer
from Rattle.tables.specs.Stubs use read_variant_lines, write_tag_lines
from native.Bool use eqb
from std.Bool use cond
from std.List use List, [], ◌++◌, ◌∷◌

-- A conditional jump is the word that skips a `b` when the condition fails, and the `b`.
abbrev size : Listed → ℕ
size (Bind _) = 0
size (Goto Branch _) = 4
size (Goto _ _) = 8
size _ = 4

abbrev offset_of : (name : ℕ) → List Listed → (here : ℕ) → ℕ
offset_of _ [] _ = 0
offset_of name (Bind other ∷ rest) here = cond (eqb name other) here (offset_of name rest here)
offset_of name (line ∷ rest) here = offset_of name rest (here + size line)

-- The distance from one place to another, as `Relative` takes it.
abbrev distance : (from to : ℕ) → ℕ
distance from to = (to + 2 ^ 32 - from) % 2 ^ 32

abbrev skipping : RelativeOp → List ℕ
skipping (BranchIf c) = encode (Relative (BranchIf (opposite c)) 8)
skipping (BranchIfZero r) = encode (Relative (BranchIfNonzero r) 8)
skipping (BranchIfNonzero r) = encode (Relative (BranchIfZero r) 8)
skipping _ = []

-- `external` is where the one listing that a stub refers to is, from the stub's start.
abbrev word : (lines : List Listed) → (external here : ℕ) → Listed → List ℕ
word _ _ _ (Emit instruction) = encode instruction
word lines _ here (Goto Branch name) =
    encode (Relative Branch (distance here (offset_of name lines 0)))
word lines _ here (Goto op name) =
    skipping op ++ encode (Relative Branch (distance (here + 4) (offset_of name lines 0)))
word _ external here (Refer op _) = encode (Relative op (distance here external))
word _ _ _ (Bind _) = []
word _ _ _ _ = []

abbrev words : (lines : List Listed) → (external here : ℕ) → List Listed → List ℕ
words _ _ _ [] = []
words lines external here (line ∷ rest) =
    word lines external here line ++ words lines external (here + size line) rest

bytes : List ℕ
bytes = words @lines@ @external@ 0 @lines@
'''


def symbols(binary):
    out = subprocess.run(['nm', '-n', binary], capture_output=True, text=True, check=True).stdout
    found = [(int(a, 16), name) for a, _, name in (l.split(None, 2) for l in out.splitlines() if len(l.split()) == 3)]
    return found


def section(binary, address):
    """The bytes of the ELF section that holds `address`, and where it starts."""
    data = open(binary, 'rb').read()
    offset, = struct.unpack_from('<Q', data, 0x28)
    size, count = struct.unpack_from('<HH', data, 0x3A)
    for i in range(count):
        _, kind, flags, start, at, length = struct.unpack_from('<IIQQQQ', data, offset + i * size)
        if flags & 4 and start <= address < start + length:
            return data[at:at + length], start
    sys.exit(f'no code at {address:#x}')


def split(text):
    """The items of a list, by the commas that no bracket holds."""
    items, depth, current = [], 0, ''
    for c in text:
        depth += (c in '([') - (c in ')]')
        if c == ',' and depth == 0:
            items.append(current.strip())
            current = ''
        else:
            current += c
    return items + ([current.strip()] if current.strip() else [])


def from_source():
    """A module that says of each listing of `stubs.rt`, written as AnTT, that it is the spec's."""
    with open(os.path.join(TABLES, 'src/stubs.rt'), encoding='utf-8') as file:
        source = file.read()
    with open(os.path.join(TABLES, '../../abi/tables/recipes/src/format.rt'), encoding='utf-8') as file:
        layout = file.read()
    numbers = {}
    for name, value in re.findall(r'const (\w+): \w+ = ([^;{]+);', layout + source):
        try:
            numbers[name] = eval(value, {'__builtins__': {}}, numbers)
        except (NameError, SyntaxError):
            pass
    addresses = {}
    for name, base, offset in re.findall(r'const (\w+): Address = Address \{\s*base: (\w+),\s*offset: ([^,]+),\s*\};', source):
        number = eval(offset, {'__builtins__': {}}, numbers)
        text = f'pos {number}' if number >= 0 else f'negsuc {-number - 1}'
        addresses[name] = f'(record {{base = {base}; offset = {text}}})'

    def term(t):
        t = t.strip()
        call = re.match(r'^([\w:]+)\((.*)\)$', t, re.S)
        if call:
            return '(' + ' '.join([call.group(1).split('::')[-1]] + [term(a) for a in split(call.group(2))]) + ')'
        if t in addresses:
            return addresses[t]
        t = re.sub(r' as u\d+$', '', t).split('::')[-1]
        if t in numbers:
            return str(numbers[t])
        return str(int(t, 0)) if re.match(r'^(0x[0-9A-Fa-f]+|\d+)$', t) else t

    words = set()
    probes = []
    for const, lines in (('READ_VARIANT', 'read_variant_lines'), ('WRITE_TAG', 'write_tag_lines')):
        body = re.search(r'pub const %s: &\[Line\] = &\[(.*?)\n\];' % const, source, re.S).group(1)
        items = [term(i) for i in split(re.sub(r'//.*', '', body))]
        words.update(w for i in items for w in re.findall(r'\b[A-Z]\w*\b', i))
        probes.append(f'probe_{lines} : {lines} ≡\n    [ ' + ',\n      '.join(items) + f' ]\nprobe_{lines} = refl\n')
    lines_names = sorted(words & {'Bind', 'Emit', 'Goto', 'Refer'})
    return ('from Rattle.a64_assembler.types use\n    ' + ', '.join(sorted(words - set(lines_names))) + '\n'
            + 'from Rattle.table_listings.types use ' + ', '.join(lines_names) + '\n'
            + 'from Rattle.tables.specs.Stubs use read_variant_lines, write_tag_lines\n'
            + 'from RattleIntegers.Integer use negsuc, pos\n'
            + 'from std.Bool use false\nfrom std.List use List, [], ◌∷◌\nfrom std.Path use refl, ◌≡◌\n\n' + '\n'.join(probes))


def run(tables, module, *command):
    """Runs antt in a project of this one module."""
    work = tempfile.mkdtemp()
    try:
        make_project(work, tables, module)
        out = subprocess.run([os.environ.get('ANTT', 'antt'), *command], cwd=work, capture_output=True, text=True)
    finally:
        shutil.rmtree(work)
    return out


def make_project(work, tables, module):
    """A project of one module, which mounts what the `tables` project mounts, and that project."""
    with open(os.path.join(tables, 'antt-project.json'), encoding='utf-8') as file:
        mounted = json.load(file)['mounts']
    mounts = {name: os.path.normpath(os.path.join(tables, path)) for name, path in mounted.items()}
    os.makedirs(os.path.join(work, 'src'))
    files = {
        'antt-project.json': json.dumps({'name': 'StubsTest', 'mounts': mounts,
                                         'native-extensions': ['nat', 'char', 'string']}),
        'src/Lib.antt': 'pub mod Test\n',
        'src/Test.antt': module,
    }
    for name, text in files.items():
        with open(os.path.join(work, name), 'w', encoding='utf-8') as file:
            file.write(text)


def main():
    project = os.path.abspath(sys.argv[1])
    out = run(project, from_source(), 'check', 'src/Test.antt')
    text = out.stdout + out.stderr
    if out.returncode != 0 or 'src/Test.antt: 2 declaration(s) admitted, 0 rejected' not in text:
        sys.exit('source: the spec and stubs.rt differ\n' + text[:4000])
    print('source: both listings are those of stubs.rt')
    if len(sys.argv) < 3:
        return
    binary = sys.argv[2]
    table = symbols(binary)
    where = {name: address for address, name in table}
    failed = False
    for symbol, lines in (('_table_read_variant', 'read_variant_lines'), ('_table_write_tag', 'write_tag_lines')):
        start = where[symbol]
        end = min(a for a, _ in table if a > start)
        code, base = section(binary, start)
        got = list(code[start - base:end - base])
        external = (where['_table_4'] + 2 ** 32 - start) % 2 ** 32
        module = MODULE.replace('@lines@', lines).replace('@external@', str(external))
        out = run(project, module, 'nf', '--whole', 'src/Test.antt', 'bytes')
        if out.returncode != 0:
            sys.exit(out.stdout + out.stderr)
        want = [int(x) for x in re.findall(r'\d+', '\n'.join(l for l in out.stdout.split('\n') if not l.startswith('src/')))]
        # The linker may pad the end of a routine to the next one's alignment.
        same = got[:len(want)] == want and len(got) - len(want) < 16 and not any(got[len(want):])
        print(f'{symbol}: {len(want) // 4} words from the spec, {len(got) // 4} in the binary: {"same" if same else "DIFFER"}')
        if not same:
            failed = True
            for i in range(0, max(len(want), len(got)), 4):
                if got[i:i + 4] != want[i:i + 4]:
                    print(f'  first at +{i:#x}: spec {bytes(want[i:i + 4]).hex()}, binary {bytes(got[i:i + 4]).hex()}')
                    break
    sys.exit(1 if failed else 0)


main()
