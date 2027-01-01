#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""One theorem's checked terms, checked again by both of antt-core's kernels. The test that `kernel_replay_test`
(replay.bzl) declares runs this, with the folders of terms in an order where each follows those that it uses.

It passes only if both kernels pass and print the same statement and axioms, the theorem rests on no axiom but those that
the target lists, and both kernels refuse a false claim, that the theorem proves an empty type. It writes manifest.json, statement.core.antt, hashes.out and term.sha256 among the test's
outputs, and prints the manifest without its list of inputs."""
import argparse, hashlib, json, os, pathlib, re, subprocess, sys, time

ALLOWED = ['Prim.Axiom.lem', 'Prim.Axiom.ac']


def sha(data):
    return hashlib.sha256(data).hexdigest()


def conclusion(printed, item):
    """The statement listing and the axioms under the item. Left out of the listing: the line that names the kernel, and
    each count of items that asked native code, which is how a kernel got there and not what it concluded."""
    lines = [re.sub(r'(items that took an answer from native code: )\d+', r'\1_', line)
             for line in printed.splitlines() if not line.startswith('kernel: ')]
    stated = [k for k, line in enumerate(lines) if re.match(rf'(sealed )?"{re.escape(item)}" [:{{]', line)]
    assert len(stated) == 1, f'{item} is stated {len(stated)} times'
    rests = re.match(r'-- it rests on .*; axioms: (.*)$', lines[stated[0] + 1])
    assert rests, f'no line of axioms under {item}: {lines[stated[0] + 1]}'
    axioms = [] if rests[1] == 'none' else re.findall(r'[A-Za-z][\w.]*', rests[1])
    return '\n'.join(lines) + '\n', lines[stated[0]], sorted(axioms)


def resolved(caches, item):
    """The name of the term itself. In a large crate, a module passes its theorem on from one of its pieces."""
    module, name = item.rsplit('.', 1)
    for path in (folder / f'{module}.oantt' for folder in caches):
        if path.is_file():
            found = re.search(rf'^--@ passes pub item {re.escape(name)} (\S+)$', path.read_text(errors='replace'), re.M)
            if found:
                return found[1]
    return item


def check(args, caches, log, kernel, extra=()):
    command = [args.antt, '--kernel', kernel, '-j', '4', '--step-limit', '400000000000', '--memory-limit', '32GiB',
               '--allow-native-ext', 'nat,char,string', '--allow-axioms', ','.join(ALLOWED), '--show', args.item]
    command += [str(c) for c in caches] + [str(e) for e in extra]
    start = time.time()
    got = subprocess.run(command, text=True, capture_output=True)
    log.write_text(got.stdout + got.stderr)
    return got, round(time.time() - start)


def last_line(got):
    return ((got.stderr.strip() or got.stdout.strip()).splitlines() or [''])[-1][-400:]


def main():
    parser = argparse.ArgumentParser(fromfile_prefix_chars='@')
    for name in ('antt', 'item', 'theorem', 'target'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--axiom', action='append', default=[])
    parser.add_argument('--excludes', action='append', default=[])
    parser.add_argument('caches', nargs='+')
    args = parser.parse_args()
    args.antt = str(pathlib.Path(args.antt).resolve())
    tmp = pathlib.Path(os.environ['TEST_TMPDIR'])
    out = pathlib.Path(os.environ.get('TEST_UNDECLARED_OUTPUTS_DIR', tmp))
    caches = [pathlib.Path(c).absolute() for c in args.caches]
    args.item = resolved(caches, args.item)

    term, size = [], 0
    for folder, short in zip(caches, args.caches):
        for path in sorted(p for p in folder.rglob('*') if p.is_file()):
            data = path.read_bytes()
            term.append(f'{sha(data)}  {short}/{path.relative_to(folder)}\n')
            size += len(data)
    (out / 'term.sha256').write_text(''.join(term))

    modes = {}
    for kernel in ('new', 'proved'):
        got, seconds = check(args, caches, out / f'{kernel}.out', kernel)
        assert got.returncode == 0 and got.stdout.rstrip().endswith('passed'), \
            f'--kernel {kernel} refused: {got.stderr[-600:]}'
        modes[kernel] = (*conclusion(got.stdout, args.item), seconds)
    assert modes['new'][0] == modes['proved'][0], 'the two kernels print different conclusions'
    listing, line, axioms, _ = modes['new']
    (out / 'statement.core.antt').write_text(listing)
    assert set(axioms) <= set(args.axiom), f'axioms {axioms}, the target names only {args.axiom}'

    got, _ = check(args, caches, out / 'hashes.out', 'new', ['--hashes'])  # for ../fingerprints/fingerprint.py
    assert got.returncode == 0, f'--hashes refused: {got.stderr[-600:]}'

    false = tmp / 'false.core.antt'
    level = ' {0}' if re.search(rf'"{re.escape(args.item)}" \{{', line) else ''
    false.write_text('data "Control.Empty" : Type 0 where\n\n"Control.claim" : "Control.Empty"\n'
                     f'"Control.claim" = "{args.item}"{level}\n')
    controls = {}
    for kernel in ('new', 'proved'):
        got, _ = check(args, caches, out / f'{kernel}.false.out', kernel, [false])
        assert got.returncode == 1 and 'Control.claim' in got.stdout + got.stderr, \
            f'--kernel {kernel} did not refuse the false claim: {last_line(got)}'
        controls[kernel] = last_line(got)

    manifest = dict(
        theorem=args.theorem, target=args.target,
        revision=os.environ.get('RATTLE_REVISION', 'not given (--test_env=RATTLE_REVISION=...)'),
        item=args.item, statement=line, statement_listing_sha256=sha(listing.encode()),
        term_sha256=sha(''.join(term).encode()), term_files=len(term), term_bytes=size, axioms=axioms,
        allowed_to_the_checker=ALLOWED, axioms_named=args.axiom, excludes=args.excludes,
        kernels={k: dict(result='passed', seconds=m[3], false_claim_refused=controls[k]) for k, m in modes.items()},
        cached_inputs='Every input is an output of a Bazel action, and Bazel may have taken any of them from its cache; '
                      'the test cannot tell which. With --disk_cache= --noremote_accept_cached none comes from a cache '
                      'outside the output base.',
        inputs=list(args.caches))
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'inputs'}, indent=1))
    print(f"replay: PASS: {args.theorem}: {len(args.caches)} folders of terms, both kernels agree, axioms {axioms or 'none'}")


try:
    main()
except AssertionError as error:
    sys.exit(f'replay: FAIL: {error}')
