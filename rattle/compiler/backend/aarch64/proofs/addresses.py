#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""addresses.py: the A64 copies of the shared proof files that bound an address below 2 ^ 47 (unit J0).

x86-64's user space has 47 bits and AArch64's has 48: a position-independent executable loads
at 0xaaaa00000000 and the vDSO at 0xffff80000000, so no address of a real run is below 2 ^ 47. The proofs that
say so (`address < 2 ^ 47`, `end_of stack < 2 ^ 47`, ...) have an A64 copy in which that line says 2 ^ 48.

    addresses.py list                 the crates that have copies, and how many files
    addresses.py generate CRATE...    writes the copies of a crate (its folder of x86-64's, under compiler/backend)
    addresses.py --check              fails if a copy is not what `generate` would write, or x86-64's file has changed
    addresses.py check CRATE...       asks antt to admit the crate with its copies over x86-64's text

`addresses.tsv` is the ground truth: one line for each line that is replaced, `PATH`, `LINE` and `TEXT`, where PATH
is relative to compiler/backend and TEXT is the line, stripped. Only those lines change, and only `2 ^ 47` in them,
but for a line that has a fourth column: that is the whole A64 line, stripped, for where the number alone is not
enough (a bound that has to be strict, and the proof of it).
`addresses.crates` says which crates `generate` has been run on, and `--check` looks at those.

A crate that is a library (it has an antt-project.json) gets a whole library in `aarch64/proofs/<the crate's path>`,
of the same name, for the AArch64 proofs to mount in place of x86-64's: the copies, a link for each other file of
`src/`, and a project file with x86-64's mounts, but for those of a library that has a copy. `--check` fails if a link or the project file is stale too.

A copy is written beside the x86-64 file's crate: in `aarch64/baseline` for `codegen/baseline`, which is a twin with
its own OVERRIDES.md, in `aarch64/link` for `link`, and in `aarch64/proofs/<the crate's path>` for the others, with the same relative path in the
crate. A file that already is a copy of the A64 twin is edited in place (its other changes are its own). A file that is
new is a whole-file copy of x86-64's, whose hash is in the OVERRIDES.md, and `--check` fails when x86-64's changes.
What a proof needs beyond the number is repaired by hand in the copy, and then the file is listed in OVERRIDES.md as
differing by more.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.normpath(os.path.join(HERE, '..', '..'))
OLD, NEW = '2 ^ 47', '2 ^ 48'
SITES = os.path.join(HERE, 'addresses.tsv')
CRATES = os.path.join(HERE, 'addresses.crates')
BEGIN = '<!-- addresses.py: begin -->'
END = '<!-- addresses.py: end -->'


def sites():
    """PATH -> [(line, text, the A64 line)]"""
    out = {}
    for row in open(SITES, encoding='utf-8'):
        row = row.rstrip('\n')
        if not row or row.startswith('#'):
            continue
        path, line, text, *own = row.split('\t')
        out.setdefault(path, []).append((int(line), text, own[0] if own else text.replace(OLD, NEW)))
    return out


def crate_root(path):
    """The folder of the crate that a file of x86-64's is in: the nearest one with a BUILD.bazel or a project file."""
    d = os.path.dirname(path)
    while d:
        full = os.path.join(BACKEND, d)
        if os.path.exists(os.path.join(full, 'BUILD.bazel')) or os.path.exists(os.path.join(full, 'antt-project.json')):
            return d
        d = os.path.dirname(d)
    raise SystemExit('no crate for ' + path)


def destination(path):
    """Where the copy of an x86-64 file goes: (its folder of the A64 package, the path in it)."""
    root = crate_root(path)
    if root.startswith('codegen/baseline'):
        return 'aarch64/baseline', path[len('codegen/baseline') + 1:]
    if root == 'link':
        return 'aarch64/link', path[len('link') + 1:]
    return os.path.join('aarch64/proofs', root), path[len(root) + 1:]


def sha(path):
    return hashlib.sha256(open(os.path.join(BACKEND, path), 'rb').read()).hexdigest()


def replaced(lines, wanted, where):
    """x86-64's lines with the wanted ones, (line, text, the A64 line) at their numbers, in their A64 form."""
    out = list(lines)
    for number, text, own in wanted:
        if number > len(out) or out[number - 1].strip() != text:
            raise SystemExit('%s:%d is not %r: x86-64\'s file changed, so the site list needs a look' % (where, number, text))
        if own == text:
            raise SystemExit('%s:%d has no %s' % (where, number, OLD))
        out[number - 1] = out[number - 1].replace(text, own)
    return out


def edited_in_place(lines, wanted):
    """The lines of an A64 file that is its own copy: every line with a listed text is in its A64 form."""
    texts = {text: own for _, text, own in wanted}
    changed = 0
    out = []
    for line in lines:
        if line.strip() in texts and OLD in line:
            line = line.replace(line.strip(), texts[line.strip()])
            changed += 1
        out.append(line)
    return out, changed


def is_library(crate):
    return not crate.startswith('codegen/baseline') and os.path.exists(os.path.join(BACKEND, crate, 'antt-project.json'))


def hand_copies():
    """{file under the backend: sha256 of x86-64's} of `addresses.hand`."""
    path = os.path.join(HERE, 'addresses.hand')
    if not os.path.exists(path):
        return {}
    return dict(line.split() for line in read_lines(path) if line and not line.startswith('#'))


def library(crate, copies, also=()):
    """For a library: {link: target} for the files that are not copied, and the text of its project file."""
    source = os.path.join(BACKEND, crate)
    package = os.path.join(BACKEND, 'aarch64/proofs', crate)
    links = {}
    for directory, _, names in os.walk(os.path.join(source, 'src')):
        for name in names:
            rest = os.path.relpath(os.path.join(directory, name), source)
            if (os.path.join('aarch64/proofs', crate, rest) not in copies
                    and os.path.join(crate, rest) not in hand_copies()):
                dest = os.path.join(package, rest)
                links[dest] = os.path.relpath(os.path.join(directory, name), os.path.dirname(dest))
    spec = json.load(open(os.path.join(source, 'antt-project.json'), encoding='utf-8'))
    # A mount of a library that has a copy is the copy.
    copied = set(open(CRATES).read().split() if os.path.exists(CRATES) else []) | set(also)

    def mounted(v):
        target = os.path.normpath(os.path.join(source, v))
        other = os.path.relpath(target, BACKEND)
        return os.path.join(BACKEND, 'aarch64/proofs', other) if other in copied and is_library(other) else target

    spec['mounts'] = {k: os.path.relpath(mounted(v), package) for k, v in spec['mounts'].items()}
    return links, json.dumps(spec, indent=2) + '\n'


def present_links(crate):
    package = os.path.join(BACKEND, 'aarch64/proofs', crate, 'src')
    return {os.path.join(d, n) for d, _, names in os.walk(package) for n in names if os.path.islink(os.path.join(d, n))}


def read_lines(path):
    return open(path, encoding='utf-8').read().split('\n')


def block_lines(overrides):
    """What the block of an OVERRIDES.md says: file -> (kind, hash or count)."""
    if not os.path.exists(overrides):
        return {}
    text = open(overrides, encoding='utf-8').read()
    if BEGIN not in text:
        return {}
    body = text.split(BEGIN)[1].split(END)[0]
    out = {}
    for m in re.finditer(r'^- `([^`]+)`: (generated|edited in place).*?<!-- (\w+) ([0-9a-f]+|\d+) -->$', body, re.M):
        out[m.group(1)] = (m.group(2), m.group(4))
    return out


def plan(crate, all_sites):
    """For a crate: {destination file: (kind, new text, source path, lines changed)} and its OVERRIDES.md path."""
    files = {}
    package = None
    for path, wanted in sorted(all_sites.items()):
        if crate_root(path) != crate:
            continue
        pkg, rest = destination(path)
        package = pkg
        dest = os.path.join(pkg, rest)
        overrides = os.path.join(BACKEND, pkg, 'OVERRIDES.md')
        known = block_lines(overrides).get(rest)
        full = os.path.join(BACKEND, dest)
        # A link to x86-64's file is not a copy.
        exists = os.path.exists(full) and not os.path.islink(full)
        # A copy of its own that is gone is written again from x86-64's file.
        if known is not None and (known[0] == 'generated' or exists):
            kind = known[0]
        else:
            kind = 'edited in place' if exists else 'generated'
        # A copy that was written here and then changed by hand, with x86-64's file as it was, is its own copy from
        # now on: its other changes stay. (A library's copies are only ever what `generate` writes.)
        if (kind == 'generated' and known is not None and not is_library(crate) and os.path.exists(full)
                and known[1] == sha(path)):
            own = '\n'.join(replaced(read_lines(os.path.join(BACKEND, path)), wanted, path))
            if open(full, encoding='utf-8').read() != own:
                kind = 'edited in place'
        if kind == 'generated':
            lines = replaced(read_lines(os.path.join(BACKEND, path)), wanted, path)
            files[dest] = (kind, '\n'.join(lines), path, len(wanted), rest)
        else:
            lines, changed = edited_in_place(read_lines(full), wanted)
            files[dest] = (kind, '\n'.join(lines), path, changed, rest)
    return files, package


def more(source):
    return sum(own != text.replace(OLD, NEW) for _, text, own in sites()[source])


def block_text(files):
    rows = []
    for dest in sorted(files):
        kind, _, source, count, rest = files[dest]
        if kind == 'generated':
            rows.append('- `%s`: generated: `%s` is `%s` on %d line%s (an address bound: user space is 48 bits), '
                        'and no other line differs from x86-64\'s `%s`. <!-- sha256 %s -->' % (
                            rest, OLD, NEW, count, '' if count == 1 else 's', source, sha(source)))
            if more(source):
                rows[-1] = rows[-1].replace('and no other line differs', '%d of them with more than the number '
                                            '(the fourth column of `addresses.tsv`), and no other line differs' % more(source))
        else:
            rows.append('- `%s`: edited in place: `%s` is `%s` on %d line%s that `addresses.tsv` lists (an address bound). '
                        'The rest of this file is its own copy. <!-- lines %d -->' % (
                            rest, OLD, NEW, count, '' if count == 1 else 's', count))
    return BEGIN + '\n' + ('\n'.join(rows)) + '\n' + END


def overrides_text(existing, package, block):
    if existing is None:
        head = ('# What differs from x86-64\'s text\n\n'
                'The files of this package that are real files beside the x86-64 crate\'s, with the same relative paths. '
                'Each is a whole-file copy with only the named lines edited.\n\n')
        return head + block + '\n'
    if BEGIN in existing:
        before = existing.split(BEGIN)[0]
        after = existing.split(END)[1] if END in existing else ''
        return before + block + after
    return existing.rstrip('\n') + '\n\n' + block + '\n'


def write(path, text):
    full = os.path.join(BACKEND, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    # Never write through a link into x86-64's file.
    if os.path.islink(full):
        os.remove(full)
    with open(full, 'w', encoding='utf-8') as f:
        f.write(text)


def cmd_generate(args):
    all_sites = sites()
    crates = [c for c in open(CRATES).read().split()] if os.path.exists(CRATES) else []
    for crate in args.crates:
        if crate not in {crate_root(p) for p in all_sites}:
            raise SystemExit('no site in %s' % crate)
        files, package = plan(crate, all_sites)
        overrides = os.path.join(BACKEND, package, 'OVERRIDES.md')
        existing = open(overrides, encoding='utf-8').read() if os.path.exists(overrides) else None
        for dest, (kind, text, source, count, rest) in files.items():
            write(dest, text)
            print('%s: %s, %d line%s' % (dest, kind, count, '' if count == 1 else 's'))
        write(os.path.join(package, 'OVERRIDES.md'), overrides_text(existing, package, block_text(files)))
        if is_library(crate):
            links, project = library(crate, files, args.crates)
            for stale in present_links(crate) - set(links):
                os.remove(stale)
            for dest, target in links.items():
                if os.path.lexists(dest):
                    os.remove(dest)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                os.symlink(target, dest)
            write(os.path.join(package, 'antt-project.json'), project)
        if crate not in crates:
            crates.append(crate)
    with open(CRATES, 'w') as f:
        f.write('\n'.join(sorted(crates)) + '\n')


def cmd_check(args):
    crates = open(CRATES).read().split() if os.path.exists(CRATES) else []
    all_sites = sites()
    bad = 0
    for crate in crates:
        files, package = plan(crate, all_sites)
        overrides = os.path.join(BACKEND, package, 'OVERRIDES.md')
        recorded = block_lines(overrides)
        for dest, (kind, text, source, count, rest) in sorted(files.items()):
            full = os.path.join(BACKEND, dest)
            if os.path.islink(full) or not os.path.exists(full):
                print('missing: ' + dest)
                bad += 1
                continue
            have = open(full, encoding='utf-8').read()
            if kind == 'generated':
                if have != text:
                    print('differs from what generate writes: ' + dest)
                    bad += 1
                if recorded.get(rest, (None, None))[1] != sha(source):
                    print('x86-64\'s %s changed since the copy (hash in %s/OVERRIDES.md)' % (source, package))
                    bad += 1
            else:
                texts = {t for _, t, _ in all_sites[source]}
                for line in have.split('\n'):
                    if line.strip() in texts and OLD in line:
                        print('still has %s: %s' % (OLD, dest))
                        bad += 1
                        break
        for source, copied in hand_copies().items():
            if source.startswith(crate + '/') and sha(source) != copied:
                print('x86-64\'s %s changed since the copy (hash in addresses.hand)' % source)
                bad += 1
        if is_library(crate):
            links, project = library(crate, files)
            have = present_links(crate)
            wrong = sorted((have - set(links)) | {d for d, t in links.items() if d not in have or os.readlink(d) != t})
            for dest in wrong:
                print('stale link, run generate %s: %s' % (crate, os.path.relpath(dest, BACKEND)))
            bad += len(wrong)
            path = os.path.join(BACKEND, package, 'antt-project.json')
            if not os.path.exists(path) or open(path, encoding='utf-8').read() != project:
                print('stale project file: %s/antt-project.json' % package)
                bad += 1
        # The block lists exactly these files.
        expected = block_text({d: v for d, v in files.items()})
        existing = open(overrides, encoding='utf-8').read() if os.path.exists(overrides) else ''
        if BEGIN in existing and expected not in existing:
            # Another crate's files may share the package, so only the lines of this crate need to be there.
            for dest, (kind, text, source, count, rest) in files.items():
                if ('`%s`' % rest) not in existing:
                    print('OVERRIDES.md of %s lacks %s' % (package, rest))
                    bad += 1
    if bad:
        print('%d difference%s' % (bad, '' if bad == 1 else 's'))
        sys.exit(1)
    print('the copies are what generate writes (%d crate%s)' % (len(crates), '' if len(crates) == 1 else 's'))


def cmd_list(args):
    all_sites = sites()
    crates = open(CRATES).read().split() if os.path.exists(CRATES) else []
    by = {}
    for path, wanted in all_sites.items():
        by.setdefault(crate_root(path), []).append((path, len(wanted)))
    for crate, files in sorted(by.items()):
        print('%-44s %3d files %4d lines %s' % (crate, len(files), sum(n for _, n in files), 'generated' if crate in crates else ''))


def cmd_antt(args):
    """Asks antt to admit a crate that has a project file, with the copies over x86-64's text."""
    antt = os.environ.get('ANTT', os.path.normpath(os.path.join(BACKEND, '../../../antt/target/release/antt')))
    all_sites = sites()
    for crate in args.crates:
        files, package = plan(crate, all_sites)
        source = os.path.join(BACKEND, crate)
        project = os.path.join(source, 'antt-project.json')
        if not os.path.exists(project):
            print('%s has no antt-project.json: its checks are the proof build of Bazel, or a scratch project' % crate)
            continue
        import shutil, tempfile
        work = tempfile.mkdtemp(prefix='addresses-')
        try:
            copy = os.path.join(work, 'crate')
            shutil.copytree(source, copy, symlinks=False)
            spec = json.load(open(project))
            spec['mounts'] = {k: os.path.normpath(os.path.join(source, v)) for k, v in spec['mounts'].items()}
            for dest, (kind, text, src, count, rest) in files.items():
                shutil.copyfile(os.path.join(BACKEND, dest), os.path.join(copy, rest))
            json.dump(spec, open(os.path.join(copy, 'antt-project.json'), 'w'), indent=2)
            env = dict(os.environ)
            env.setdefault('ANTT_CACHE_DIR', os.path.expanduser('~/agents/addresses/cache'))
            os.makedirs(env['ANTT_CACHE_DIR'], exist_ok=True)
            run = subprocess.run([antt, 'check', '--no-cache', 'src'], cwd=copy, env=env, capture_output=True, text=True)
            lines = (run.stdout + run.stderr).splitlines()
            for l in lines:
                if re.match(r'^src/.*: [0-9]+ declaration', l) or 'checked together' in l or re.match(r'^src/.*:[0-9]+:[0-9]+: [A-Z]', l):
                    print(l[:300])
            if run.returncode != 0:
                print('%s: not admitted' % crate)
                sys.exit(1)
        finally:
            shutil.rmtree(work, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    sub = parser.add_subparsers(dest='command')
    sub.add_parser('list')
    g = sub.add_parser('generate')
    g.add_argument('crates', nargs='+')
    c = sub.add_parser('check')
    c.add_argument('crates', nargs='+')
    args = parser.parse_args()
    if args.check:
        cmd_check(args)
    elif args.command == 'list':
        cmd_list(args)
    elif args.command == 'generate':
        cmd_generate(args)
    elif args.command == 'check':
        cmd_antt(args)
    else:
        parser.print_help()


main()
