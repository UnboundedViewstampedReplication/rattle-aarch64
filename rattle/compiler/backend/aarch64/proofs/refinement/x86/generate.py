#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""generate.py: `Rattle.x86_processor` for AArch64, a generated copy of `refinement/x86`.

`build(out, mount, resolve)` writes OUT/x86_processor from the mount `bootstrap/mounts` made in
build/mounts-proofs, with the files of this folder in their places (`X.antt`) and its patches applied
(`X.antt.patch`), by the path under `refinement/x86`. It also mounts what `theory/processor` mounts.
`../linux/generate.py OUT` calls it, and `generate.py OUT` does that alone (`check.sh`). Nothing in this folder is written or deleted.
"""

import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.normpath(os.path.join(HERE, '..', '..', '..', '..'))
THEIRS = os.path.join(BACKEND, 'refinement', 'x86')
CHIP = os.path.join(BACKEND, 'aarch64', 'theory', 'processor')
RATTLE = os.path.dirname(os.path.dirname(BACKEND))
# AArch64 copies of x86-64's libraries that stand in the same place.
REPLACED = {os.path.join(BACKEND, 'refinement', name): os.path.join(BACKEND, 'aarch64', 'proofs', 'refinement', name)
            for name in ('function', 'threads')}
# x86-64's libraries that AArch64 patches in place: the files and patches of `process` here, by their
# paths under the library's `src`.
PATCHED = {os.path.join(BACKEND, 'refinement', 'model', 'process'): os.path.join(HERE, '..', 'process')}


def project(folder):
    return json.load(open(os.path.join(folder, 'antt-project.json')))


def write_project(folder, it):
    path = os.path.join(folder, 'antt-project.json')
    if os.path.lexists(path):
        os.remove(path)
    with open(path, 'w') as f:
        json.dump(it, f, indent=2)
        f.write('\n')


def targets(folder, it):
    """Mount name -> the folder it means on AArch64, before any copy."""
    out = {}
    for name, value in it.get('mounts', {}).items():
        to = os.path.normpath(os.path.join(folder, value))
        out[name] = REPLACED.get(to, to)
    return out


def resolver(out):
    """`resolve`, and the folders that it moves to the model in OUT."""
    model = os.path.join(BACKEND, 'refinement', 'model', 'source')
    moved = {os.path.join(model, 'x86'): os.path.join(out, 'chip'),
             os.path.join(model, 'x86-user'): os.path.join(out, 'user')}

    def resolve(folder, seen={}):
        """The folder to mount for `folder`: a copy, if it or a mount of it rests on the model."""
        folder = REPLACED.get(folder, folder)
        if folder in moved:
            return moved[folder]
        if folder in seen:
            return seen[folder]
        seen[folder] = folder
        if not os.path.exists(os.path.join(folder, 'antt-project.json')):
            return folder
        it = project(folder)
        mounts = {name: resolve(to) if to != folder else to for name, to in targets(folder, it).items()}
        if any(mounts[n] != os.path.normpath(os.path.join(folder, v)) for n, v in it.get('mounts', {}).items() if v != '.'):
            copy = os.path.join(out, 'ext', it['name'])
            seen[folder] = copy
            shutil.rmtree(copy, ignore_errors=True)
            os.makedirs(copy)
            src = os.path.join(folder, it.get('src', 'src'))
            if folder in PATCHED:
                overlay(folder, copy, src, PATCHED[folder])
            else:
                shutil.copytree(src, os.path.join(copy, 'src'), symlinks=False)
            it['src'] = 'src'
            it['mounts'] = {n: ('.' if to == folder else to) for n, to in mounts.items()}
            write_project(copy, it)
        return seen[folder]

    return resolve, moved


def overlay(mount, dest, theirs, own):
    """The text of `mount` in `dest`/src, with the files and patches of `own` by their paths under `theirs`."""
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(os.path.join(mount, 'src'), os.path.join(dest, 'src'), symlinks=True)
    places = {}
    for directory, _, names in os.walk(os.path.join(mount, 'src')):
        for name in names:
            path = os.path.join(directory, name)
            at = os.path.join(dest, 'src', os.path.relpath(path, os.path.join(mount, 'src')))
            places[os.path.relpath(os.path.realpath(path), theirs)] = at
            if os.path.islink(at):
                os.remove(at)
                shutil.copy(path, at)
    for path in sorted(glob.glob(os.path.join(own, '**', '*.antt'), recursive=True)):
        rel = os.path.relpath(path, own)
        # A crate's `lemmas/` are mounted as `src/specs/Lemmas/`, also a file that x86-64's crate has no counterpart of.
        new = os.path.join('specs', 'Lemmas', rel[len('lemmas/'):]) if rel.startswith('lemmas/') else rel
        shutil.copy(path, places.get(rel, os.path.join(dest, 'src', new)))
    for path in sorted(glob.glob(os.path.join(own, '**', '*.antt.patch'), recursive=True)):
        rel = os.path.relpath(path, own)[:-len('.patch')]
        if rel not in places:
            # The mount writes this list of modules itself: take the modules that the patch adds.
            added = [l[1:] for l in open(path) if l.startswith('+pub mod ')]
            to = os.path.join(dest, 'src', rel)
            lines = open(to).read()
            os.remove(to)
            open(to, 'w').write(lines + ''.join(added))
            continue
        to = places[rel]
        run = subprocess.run(['patch', '-F0', '--no-backup-if-mismatch', to, path], capture_output=True, text=True)
        if run.returncode != 0:
            raise SystemExit("%s no longer fits x86-64's text:\n%s" % (path, run.stdout + run.stderr))


def build(out, mount, resolve):
    """OUT/x86_processor. `resolve` gives the folder that a mount means on AArch64."""
    dest = os.path.join(out, 'x86_processor')
    overlay(mount, dest, THEIRS, HERE)
    # `Internal` is for x86-64's proofs of `Rattle.x64` code, and there is no AArch64 copy of it.
    listed = os.path.join(dest, 'src', 'specs.antt')
    lines = open(listed).readlines()
    lines.remove('pub mod Internal\n')
    open(listed, 'w').writelines(lines)
    os.remove(os.path.join(dest, 'src', 'specs', 'Internal.antt'))
    shutil.rmtree(os.path.join(dest, 'src', 'specs', 'Internal'))
    project = json.load(open(os.path.join(mount, 'antt-project.json')))
    mounts = {}
    for folder, it in ((CHIP, json.load(open(os.path.join(CHIP, 'antt-project.json')))), (mount, project)):
        for name, value in it['mounts'].items():
            to = os.path.normpath(os.path.join(folder, value))
            mounts[name] = '.' if to == mount and name == 'Rattle.x86_processor' else resolve(to)
    mounts['A64Processor'] = resolve(CHIP)
    project['mounts'] = mounts
    with open(os.path.join(dest, 'antt-project.json'), 'w') as f:
        json.dump(project, f, indent=2)
        f.write('\n')
    return dest


def main():
    """OUT/x86_processor alone, over the model that `model/a64-linux/generate.py OUT` wrote."""
    out = os.path.abspath(sys.argv[1])
    resolve, moved = resolver(out)
    theirs = os.path.join(RATTLE, 'build', 'mounts-proofs', 'x86_processor')
    moved[theirs] = os.path.join(out, 'x86_processor')
    print('x86_processor: under %s' % build(out, theirs, resolve))


if __name__ == '__main__':
    main()
