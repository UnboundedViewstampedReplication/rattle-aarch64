#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a Mac archive and generate a Clang module for selected scalar exports."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
IDENT = r'[A-Za-z][A-Za-z0-9_]*'


def metadata(kit, manifest, exports, work, build):
    cross = build.cross
    targets = {}
    seen = set()
    for request in exports:
        m = re.fullmatch(f'({IDENT})::({IDENT})(?:=({IDENT}))?', request)
        if not m:
            raise ValueError(f'expected crate::function or crate::function=alias, got {request!r}')
        crate, name, alias = m.groups()
        if (alias or name) in seen or name in targets:
            raise ValueError(f'duplicate export or alias: {request}')
        seen.add(alias or name)
        targets[name] = (crate, alias or name)
    faces = {name: kit / 'lib' / name for name in cross.LIBRARY}
    rows = []
    units = cross.project(manifest)
    needed = {dep for _, _, deps in units for dep in deps}
    for crate, file, deps in units:
        src = manifest.parent / file
        common = ['--crate-name', crate, '--library-crates', ','.join(cross.LIBRARY)]
        for dep in deps:
            common.extend(['--interface', faces[dep].with_suffix('.interface'),
                           '--codegen-interface', faces[dep].with_suffix('.codegen-interface')])

        def emit(step, out):
            subprocess.run([kit / 'bin/rattle-host', step, *common, '--output', out, src], check=True)

        if crate in needed:
            faces[crate] = work / crate
            for stage in ['interface', 'codegen-interface']:
                emit(stage, faces[crate].with_suffix('.' + stage))
        selected = [name for name, (owner, _) in targets.items() if crate == owner]
        if not selected:
            continue
        declared = {name for _, name, _, _ in build.exports(build.read([src])[0])}
        for name in selected:
            if name not in declared:
                raise ValueError(f'{crate}::{name}: expected an unmangled C export in {file}')
        mir = work / (crate + '.mir')
        emit('mir', mir)
        signatures = subprocess.check_output(['node', HERE / 'read.mjs', mir,
                                             *(crate + '::' + name for name in selected)])
        for row in json.loads(signatures):
            name = row['path'].split('::')[1]
            rows.append(dict(row, symbol=name, alias=targets.pop(name)[1]))
    if targets:
        raise ValueError('unknown crate for export ' + next(iter(targets)))
    return rows


def project_declarations(rows, work):
    # AS020 reads declaration text for its legacy C and Rust files and stack checks.
    # These signatures are never compiled. Only the original project supplies machine code.
    folder = work / 'signatures'
    folder.mkdir()
    lines = []
    for row in rows:
        params = ', '.join(f'x{i}: {kind}' for i, kind in enumerate(row['args']))
        result = ' -> ' + row['result'] if row['result'] else ''
        lines.append(f'#[unsafe(no_mangle)] pub extern "C" fn {row["symbol"]}({params}){result} {{}}')
    (folder / 'exports.rt').write_text('\n'.join(lines))
    manifest = folder / 'exports.crates'
    manifest.write_text('exports exports.rt std\n')
    return manifest


def module_files(folder, module, rows, build):
    archive = folder / 'libexports.a'
    names = subprocess.check_output(['xcrun', 'nm', '-gUj', archive], text=True).splitlines()
    lines = ['#pragma once', '#include <stdbool.h>', '#include <stdint.h>', '#include <stddef.h>',
             '#ifdef __cplusplus', 'extern "C" {', '#endif']
    for row in rows:
        symbol = '_' + row['symbol']
        if names.count(symbol) != 1:
            raise ValueError(f'{row["path"]}: expected exactly one defined symbol {symbol}')
        args = ', '.join(build.SCALARS[kind] for kind in row['args']) or 'void'
        result = build.SCALARS[row['result']] if row['result'] else 'void'
        lines.append(f'{result} {module}_{row["alias"]}({args}) __asm__("{symbol}");')
    include = folder / 'include'
    include.mkdir()
    header = include / (module + '.h')
    header.write_text('\n'.join([*lines, '#ifdef __cplusplus', '}', '#endif', '']))
    (include / 'module.modulemap').write_text(
        f'module {module} {{\n  header "{module}.h"\n  export *\n}}\n')
    (folder / 'exports.json').write_text(json.dumps(rows, indent=2) + '\n')
    for ext in ['h', 'rs']:
        (folder / ('exports.' + ext)).unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('project', type=Path)
    parser.add_argument('--kit', type=Path, required=True)
    parser.add_argument('--module', required=True)
    parser.add_argument('--export', action='append', required=True)
    parser.add_argument('--unproved', action='store_true', required=True)
    parser.add_argument('-o', type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(IDENT, args.module):
        parser.error('expected an ASCII module identifier')
    if args.o.exists() or args.o.is_symlink():
        parser.error('choose a new output directory')
    kit = args.kit.resolve(strict=True)
    sys.path.insert(0, str(kit / 'share/rattle/macos/library'))
    import build
    try:
        project = args.project.resolve(strict=True)
        with tempfile.TemporaryDirectory(dir=args.o.absolute().parent) as tmp:
            work = Path(tmp).resolve()
            if work.is_relative_to(project.parent):
                raise ValueError('choose an output directory outside the project')
            source = shutil.copytree(project.parent, work / 'source', ignore=shutil.ignore_patterns('.git'))
            manifest = source / project.name
            rows = metadata(kit, manifest, args.export, work, build)
            native = argparse.Namespace(compiler=kit / 'bin/rattle-host', library=kit / 'share/rattle/library',
                                        mode='--baseline', image=None)
            subprocess.run(build.cross.command(native, manifest, work), cwd=work, check=True)
            out = work / 'out'
            build.library(project_declarations(rows, work), [], work / 'image.s', 'exports', out)
            module_files(out, args.module, rows, build)
            out.rename(args.o)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'bindings: {exc}\n')


if __name__ == '__main__':
    main()
