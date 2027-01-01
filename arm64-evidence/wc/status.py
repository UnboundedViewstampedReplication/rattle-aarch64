#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check published records without running the proof kernel."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent


def require(ok, label):
    if not ok:
        raise ValueError(label)


def receipt(file, modules):
    log = (ROOT / 'records' / file).read_text()
    require(not re.search(r'[1-9]\d* (rejected|with holes)', log), file)
    counts = re.findall(r'^src/(\w+)\.antt: (\d+) declaration\(s\) admitted, '
                        r'0 rejected, 0 with holes', log, re.M)
    require([name for name, _ in counts] == modules.split(), file)
    for name, _ in counts:
        path = f'src/{name}.antt'
        digest = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        require(f'{digest}  {path}' in log.splitlines(), path)
    return sum(int(count) for _, count in counts)


def frames():
    log = (ROOT / 'records/frames.txt').read_text().splitlines()
    for name, row in [('Frame', 3), ('NativeFrame', 1)]:
        source = (ROOT / f'src/{name}.antt').read_text()
        body = source.split('words = [', 1)[1].split(']', 1)[0]
        words = [f'{int(x, 16):08x}' for x in body.split(',')]
        require(log[row].startswith(f'PASS {name} __RTEXT,__text ') and
                log[row].split()[4:] == words, name)


def hashed(log, paths):
    for path in paths:
        digest = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        require(any(line.startswith(digest + '  ') and line.endswith(path)
                    for line in log.splitlines()), path)


def mach_o():
    sys.path.insert(0, str(ROOT / 'macho'))
    from broken import CONTROLS
    from image import RATTLE_EMIT, STATUS, changes, linked, listed

    count = receipt('macho.txt', 'MachO MachORead MachOFetch SmallImage Answer AnswerChanges RattleHeader '
                    'NativeHello NativeLayout NativeCheck NativeWriter NativeSupported')
    log = (ROOT / 'records/macho.txt').read_text().splitlines()
    for name, _, _, refused, *_ in CONTROLS:
        line, = [line for line in log if line.startswith(f'PASS {name}: ')]
        told = line.split(': ', 1)[1]
        require(refused <= set(told.removeprefix('refused ').split(', ')) if refused else told == 'accepted', name)
    require(sum(line.startswith('PASS ') for line in log) == len(CONTROLS), 'altered loaders')
    record = (ROOT / 'records/linked.txt').read_text().splitlines()
    image, header = linked(), listed('RattleHeader.antt', 'header')
    require(f'PASS linked {len(image)} bytes {hashlib.sha256(image).hexdigest()}' in record, 'linked file')
    require(f'PASS rattle 16620136 bytes, {len(header)} of them the header {RATTLE_EMIT}' in record, 'Rattle program')
    native = (ROOT / 'records/image.txt').read_text()
    hashed(native, ['src/Answer.antt', 'src/AnswerChanges.antt'])
    ran = dict(re.findall(r'^PASS (\w+).*: (.*)$', native, re.M))
    require(f'PASS answer {hashlib.sha256(image).hexdigest()}: status 42' in native.splitlines()
            and list(ran) == ['answer', *changes()] and 'FAIL' not in native, 'files on Apple Silicon')
    for name in changes():
        require(ran[name] == f'status {STATUS[name]}' if STATUS.get(name) is not None
                else not ran[name].startswith('status '), name)
    altered = sum(bool(refused) for _, _, _, refused, *_ in CONTROLS)
    print(f'WC04   {count} declarations, two real files, {len(changes())} changed files, '
          f'exit 42 on Apple Silicon, {altered} altered versions rejected')


def oracle():
    sys.path.insert(0, str(ROOT / 'oracle'))
    from compare import compare
    result = compare(ROOT / 'records')
    log = (ROOT / 'records/oracle.txt').read_text()
    proof = (ROOT / 'records/antt.txt').read_text()
    require(result in log.splitlines(), 'Lean comparison')
    require('run_word equalities: 34, 13 fields per case' in proof
            and 'src/Model.antt: 36 declaration(s) admitted, 0 rejected, 0 with holes' in proof,
            'AnTT comparison')
    inputs = ['records/before.txt', 'records/after.txt']
    hashed(log, inputs + ['records/encoded.txt', 'records/lean.txt', 'oracle/encode.rt',
                          'oracle/encode.sh', 'oracle/Model.lean', 'oracle/driver.c',
                          'oracle/hardware.py', 'oracle/compare.py'])
    hashed(proof, inputs + ['oracle/Model.antt', 'oracle/model.py', 'oracle/model.sh'])
    print('WC12   26 forms, 34 steps, 442 fields per model')


def generated(log, name, count, emit, *args):
    source = StringIO()
    with redirect_stdout(source):
        emit(*args)
    digest = hashlib.sha256(source.getvalue().encode()).hexdigest()
    filename = f'src/{name}.antt'
    require(f'{digest}  {filename}' in log.splitlines(), filename)
    rejected = int(name == 'Mutated')
    summary = f'{filename}: {count} declaration(s) admitted, {rejected} rejected, 0 with holes'
    require(sum(line.startswith(summary) for line in log.splitlines()) == 1, name)


def matrix():
    sys.path.insert(0, str(ROOT / 'matrix'))
    from proofs import generate, vectors
    from steps import main as emit_steps
    from vectors import matrix as inputs

    compiler = (ROOT / 'records/compiler.txt').read_text()
    log = (ROOT / 'records/matrix.txt').read_text()
    steps = (ROOT / 'records/steps.txt').read_text()
    hashed(compiler, ['matrix/vectors.py', 'matrix/compiler.sh', 'oracle/encode.rt',
                      'records/vectors.tsv', 'records/encoded.txt'])
    hashed(log, ['matrix/proofs.py', 'matrix/check.sh', 'matrix/Readback.antt',
                 'records/vectors.tsv'])
    hashed(steps, ['matrix/steps.py', 'matrix/steps.sh', 'oracle/Model.antt',
                   'oracle/model.py', 'records/before.txt', 'records/after.txt'])
    rows = vectors(ROOT / 'records/vectors.tsv')
    require([(n, term) for n, _, term in rows] == [(n, term) for n, _, term in inputs()],
            'compiler cases')
    original = dict(line.split() for line in (ROOT / 'records/encoded.txt').read_text().splitlines())
    require({n[:-3]: f'{word:08x}' for n, word, _ in rows if n.endswith('001')} == original,
            'WC12 reference words')
    for mode in ('Encode', 'Roundtrip', 'Mutated'):
        generated(log, mode, 0 if mode == 'Mutated' else 250, generate, rows, mode)
    generated(steps, 'Steps', 35, emit_steps)
    require('TypeMismatch: in `check_movz001`' in log and
            'PASS one-bit encoding mutation rejected' in log.splitlines(), 'negative control')
    print('WC14   250 encodings, 250 round trips, 35 steps, one-bit mutation rejected')


def maximum():
    sys.path.insert(0, str(ROOT / 'max'))
    from controls import CONTROLS

    count = receipt('maximum.txt', 'Always Maximum MaximumSource MaximumConditions MaximumExample')
    log = (ROOT / 'records/maximum.txt').read_text().splitlines()
    for name, _, _, refused in CONTROLS:
        told = f"refused {', '.join(sorted(refused))}" if refused else 'accepted'
        require(sum(line.startswith(f'PASS {name}: {told}') for line in log) == 1, name)
    require(sum(line.startswith('PASS ') for line in log) == len(CONTROLS), 'maximum controls')
    altered = sum(bool(refused) for *_, refused in CONTROLS)
    print(f'WC07   {count} declarations, {altered} altered branches rejected')


def two_words():
    sys.path.insert(0, str(ROOT / 'exit'))
    from altered import CONTROLS
    from native import checked_words

    count = receipt('exit.txt', 'OneWrite Implementing Constant Addition Exit42 TwoWordsExample')
    log = (ROOT / 'records/exit.txt').read_text().splitlines()
    for name, _, _, refused in CONTROLS:
        told = f"refused {', '.join(sorted(refused))}" if refused else 'accepted'
        require(f'PASS {name}: {told}' in log, name)
    require(sum(line.startswith('PASS ') for line in log) == len(CONTROLS), 'altered versions')
    native = (ROOT / 'records/native.txt').read_text()
    hashed(native, ['src/Constant.antt', 'src/Addition.antt'])
    constant, addition = (' '.join(f'{word:08x}' for word in checked_words(name))
                          for name in ('Constant.antt', 'Addition.antt'))
    require(f'PASS main {constant}: status 42' in native.splitlines(), 'native status')
    require(f'PASS sum {addition}: ' in native and native.count('PASS ') == 3 and 'FAIL' not in native,
            'native sums')
    altered = sum(bool(refused) for *_, refused in CONTROLS)
    print(f'WC06   {count} declarations, exit 42 on Apple Silicon, {altered} altered versions rejected')


def composed():
    sys.path.insert(0, str(ROOT / 'compose'))
    from wrong import CONTROLS

    count = receipt('compose.txt', 'Addition Following Stacked AddThree AddThreeCall AddThreeRun '
                    'AddThreeSource AddThreeCaller Leaf Linked LinkedExample')
    log = (ROOT / 'records/compose.txt').read_text()
    added = int(re.search(r'^src/Addition\.antt: (\d+) ', log, re.M)[1])
    for name, _, _, refused in CONTROLS:
        line, = [line for line in log.splitlines() if line.startswith(f'PASS {name}: ')]
        told = line.split(': ', 1)[1]
        require(refused <= set(told.removeprefix('refused ').split(', ')) if refused else told == 'accepted', name)
    require(sum(line.startswith('PASS ') for line in log.splitlines()) == len(CONTROLS), 'altered callers')
    altered = sum(bool(refused) for *_, refused in CONTROLS)
    print(f'WC09   {count - added} declarations for two functions in one simulation, '
          f'{altered} altered versions rejected')


def expressions():
    sys.path.insert(0, str(ROOT / 'expression'))
    from changed import CONTROLS

    count = receipt('expression.txt', 'Expression ExpressionWords ExpressionRun ExpressionCorrect ExpressionSource '
                    'ExpressionImplements ExpressionStacked ExpressionExample')
    log = (ROOT / 'records/expression.txt').read_text().splitlines()
    for name, _, _, refused, *_ in CONTROLS:
        line, = [line for line in log if line.startswith(f'PASS {name}: ')]
        told = line.split(': ', 1)[1]
        require(refused <= set(told.removeprefix('refused ').split(', ')) if refused else told == 'accepted', name)
    emulated = [line for line in log if re.match(r'PASS \d+ expressions, \d+ calls: ', line)]
    require(len(emulated) == 1 and sum(line.startswith('PASS ') for line in log) == len(CONTROLS) + 1,
            'altered compilers')
    altered = sum(bool(refused) for _, _, _, refused, *_ in CONTROLS)
    print(f'WC11   {count} declarations with those of WC10, {emulated[0].split()[1]} expressions in an emulator, '
          f'{altered} altered versions rejected')


if __name__ == '__main__':
    frames()
    abi = receipt('abi.txt', 'Base Arithmetic Memory Control Sequence Frame NativeFrame')
    print(f'WC03   {abi} declarations and two Mach-O prologues')
    mach_o()
    processor = receipt('processor.txt', 'Roles Calling DarwinStep Processor')
    print(f'WC05   {processor} declarations including a fetched RET')
    two_words()
    maximum()
    spill = receipt('spill.txt', 'Spill SpillCases')
    print(f'WC08   {spill} declarations for a 16-byte frame, six altered programs')
    composed()
    expressions()
    oracle()
    matrix()
