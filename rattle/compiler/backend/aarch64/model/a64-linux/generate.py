#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""generate.py: the model of an AArch64 Linux process, as a generated copy of x86-64's.

    generate.py [--refresh] [OUT]     writes OUT/chip (library X86) and OUT/user (library X86User)

--refresh writes kept.txt, the list of x86-64's modules that a64_linux.bzl takes for Bazel.

`chip` is x86-64's chip library without the modules that rest on its registers, with the files of
`chip/` here in their places. `user` is x86-user with the patches of `user/` here applied.
The libraries keep their names, so that what mounts x86-64's model mounts this one unchanged.
OVERRIDES.md says one line about each file here. The text that is written is not committed.
"""

import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, '..', '..', '..', '..', '..'))
X86 = os.path.join(RATTLE, 'build', 'x86-model')
# Modules that rest on the registers of x86-64 by name only, and check as they are over ours.
KEEP = {'Machine.Request', 'Machine.Prog'}
# The modules of x86-64 whose meaning everything else that names a register depends on.
# Modules that name x86-64's modules by their paths, without a `use` line, and those of x86-64's guests
# and early reads, which want the parts of `Paging` that are not here.
BY_PATH = ('Proofs.Encode', 'Proofs.Unfold', 'Exec.GuestPaging', 'Proofs.GuestPaging', 'Exec.EarlyReads')
ROOTS = {'State.Regs', 'State.Interrupt', 'State.Mode', 'Machine.Processor'}
# Modules of x86-user that speak of x86-64's instructions only, and that nothing here needs.
LEFT_OUT = {'Proofs.Plain', 'Proofs.Subset', 'Proofs.Tidy', 'Proofs.Proved', 'Exec.PlainHost'}
USE = re.compile(r'^(?:pub )?(?:from \S+ )?(?:use|mod) (X86(?:\.[^\s{.]+)+)', re.M)


def modules(root):
    """Module name -> path, of the .antt files under root."""
    out = {}
    for directory, _, names in os.walk(root):
        for name in names:
            if name.endswith('.antt'):
                path = os.path.join(directory, name)
                out[os.path.relpath(path, root)[:-5].replace(os.sep, '.')] = path
    return out


def imports(path, have):
    text = re.sub(r'--[^\n]*', '', open(path, encoding='utf-8').read())
    out = set()
    for match in USE.finditer(text):
        parts = match.group(1).split('.')[1:]
        while parts and '.'.join(parts) not in have:
            parts.pop()
        if parts:
            out.add('.'.join(parts))
    return out


def chip_files():
    """Module -> path: x86-64's chip modules that still mean something, and ours."""
    theirs = modules(os.path.join(X86, 'x86'))
    ours = modules(os.path.join(HERE, 'chip'))
    names = set(theirs) | set(ours)
    uses = {m: imports(p, names) for m, p in theirs.items() if not (m == 'Lib' or m.endswith('.Lib'))}
    gone = {m for m in ROOTS if m not in ours}
    changed = True
    while changed:
        changed = False
        for module, needed in uses.items():
            if module in gone or module in ours or module in KEEP:
                continue
            if any(n in gone or (n in ROOTS) for n in needed):
                gone.add(module)
                changed = True
    files = {m: p for m, p in theirs.items() if m not in gone and not m.startswith(BY_PATH)}
    files.update(ours)
    return files


def write(out, files, spec):
    for module, path in files.items():
        dest = os.path.join(out, 'src', module.replace('.', os.sep) + '.antt')
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        text = open(path, encoding='utf-8').read()
        # A `Lib` or a root names its parts, and a part that is gone is not named.
        text = '\n'.join(line for line in text.split('\n') if not dead(line, module, files))
        with open(dest, 'w', encoding='utf-8') as f:
            f.write(text)
    with open(os.path.join(out, 'antt-project.json'), 'w', encoding='utf-8') as f:
        json.dump(spec, f, indent=2)
        f.write('\n')


def dead(line, module, files):
    match = re.match(r'^pub mod (\S+)\s*$', line)
    if not match:
        return False
    parts = module.split('.')
    if parts[-1] == 'Lib':
        parts.pop()
    name = '.'.join(parts + [match.group(1)])
    return not any(m == name or m.startswith(name + '.') for m in files)


def patch(src):
    """Applies user/**.patch. A patch that no longer fits x86-64's text exactly stops the run."""
    for directory, _, names in os.walk(os.path.join(HERE, 'user')):
        for name in sorted(names):
            if name.endswith('.patch'):
                run = subprocess.run(['patch', '-p1', '-F0', '--no-backup-if-mismatch', '-i', os.path.join(directory, name)],
                                     cwd=src, capture_output=True, text=True)
                if run.returncode != 0:
                    raise SystemExit('%s no longer fits x86-64\'s text:\n%s' % (name, run.stdout + run.stderr))


def kept(files, user):
    """kept.txt's lines: the modules taken from x86-64's model."""
    out = []
    for library, paths in (('x86', files.values()), ('x86-user', user.values())):
        root = os.path.join(X86, library)
        out += [library + '/' + os.path.relpath(p, root).replace(os.sep, '/') for p in paths if p.startswith(root + os.sep)]
    return sorted(out)


def check_kept(files, user, refresh):
    """a64_linux.bzl takes what kept.txt lists, so it has to be what is computed here."""
    path = os.path.join(HERE, 'kept.txt')
    lines = open(path, encoding='utf-8').read().split('\n')
    header = [line for line in lines if line.startswith('#')]
    want = kept(files, user)
    if refresh:
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(header + want) + '\n')
    elif sorted(line for line in lines if line and not line.startswith('#')) != want:
        raise SystemExit('kept.txt differs from what x86-64\'s model gives: run generate.py --refresh')


def main():
    refresh = '--refresh' in sys.argv[1:]
    args = [a for a in sys.argv[1:] if a != '--refresh']
    out = os.path.abspath(args[0] if args else os.path.join(RATTLE, 'build', 'a64-model'))
    shutil.rmtree(out, ignore_errors=True)
    lib = os.path.join(RATTLE, 'antt', 'lib')
    base = {'native': os.path.join(lib, 'native'), 'std': lib}
    chip = dict(base, A64=os.path.join(RATTLE, 'compiler', 'backend', 'aarch64', 'model', 'a64'))
    extensions = ['nat', 'char', 'string']

    def spec(name, mounts, dest):
        return {'name': name, 'src': 'src',
                'mounts': {k: os.path.relpath(v, dest) for k, v in mounts.items()},
                'native-extensions': extensions}

    files = chip_files()
    write(os.path.join(out, 'chip'), files, spec('X86', chip, os.path.join(out, 'chip')))
    user = modules(os.path.join(X86, 'x86-user'))
    user = {m: p for m, p in user.items() if m not in LEFT_OUT}
    check_kept(files, user, refresh)
    write(os.path.join(out, 'user'), user,
          spec('X86User', dict(chip, X86=os.path.join(out, 'chip')), os.path.join(out, 'user')))
    patch(os.path.join(out, 'user', 'src'))
    print('chip: %d modules, user: %d modules, under %s' % (len(files), len(user), out))


main()
