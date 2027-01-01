#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""generate.py OUT: `Rattle.linux` for AArch64, a generated copy of x86-64's.

OUT holds the model that `../../../model/a64-linux/generate.py OUT` wrote (OUT/chip, OUT/user). This
writes OUT/linux: the mount of `refinement/linux` that `bootstrap/mounts` made in build/mounts-proofs,
with the files of this folder in their places (`X.antt`) and its patches applied (`X.antt.patch`), by
the path under `refinement/linux`. A library that mounts x86-64's model, itself or through another,
is copied to OUT/ext and mounts AArch64's. Nothing in this folder is written or deleted.
"""

import importlib.util
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.path.normpath(os.path.join(HERE, '..', '..', '..', '..', '..', '..'))
BACKEND = os.path.join(RATTLE, 'compiler', 'backend')
THEIRS = os.path.join(BACKEND, 'refinement', 'linux')
MOUNT = os.path.join(RATTLE, 'build', 'mounts-proofs', 'linux')
spec = importlib.util.spec_from_file_location('x86_twin', os.path.join(HERE, '..', 'x86', 'generate.py'))
x86 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(x86)
project, write_project, targets = x86.project, x86.write_project, x86.targets


def main():
    out = os.path.abspath(sys.argv[1])
    resolve, moved = x86.resolver(out)

    # `Rattle.runtime` is here only for the AArch64 numbers of the language's calls.
    runtime = os.path.join(out, 'runtime')
    shutil.rmtree(runtime, ignore_errors=True)
    os.makedirs(os.path.join(runtime, 'src', 'specs'))
    shutil.copy(os.path.join(BACKEND, 'aarch64', 'runtime', 'specs', 'Calls.antt'), os.path.join(runtime, 'src', 'specs'))
    open(os.path.join(runtime, 'src', 'Lib.antt'), 'w').write('pub mod specs\n')
    open(os.path.join(runtime, 'src', 'specs.antt'), 'w').write('pub mod Calls\n')

    linux = os.path.join(out, 'linux')
    x86.overlay(MOUNT, linux, THEIRS, HERE)
    # `CallNumbers` has no x86-64 file of its own: it is listed here.
    listed = os.path.join(linux, 'src', 'specs.antt')
    lines = open(listed).read()
    os.remove(listed)
    open(listed, 'w').write(lines + 'pub mod CallNumbers\npub mod ReadBack\n')
    # x86-64's processor library is a mount of this one, and AArch64's has its own files.
    theirs = os.path.join(os.path.dirname(MOUNT), 'x86_processor')
    moved[theirs] = os.path.join(out, 'x86_processor')
    x86.build(out, theirs, resolve)

    it = project(MOUNT)
    mounts = {name: (to if to == MOUNT else resolve(to)) for name, to in targets(MOUNT, it).items()}
    mounts['Rattle.linux'] = '.'
    mounts['Rattle.runtime'] = runtime
    runtime_mounts = {'Rattle.runtime': '.'}
    for name in ('RattleLinux', 'native', 'std'):
        runtime_mounts[name] = mounts[name]
    write_project(runtime, {'name': 'Mounted_runtime', 'mounts': runtime_mounts,
                            'native-extensions': it['native-extensions']})
    it['mounts'] = mounts
    write_project(linux, it)
    print('linux: under %s' % linux)


main()
