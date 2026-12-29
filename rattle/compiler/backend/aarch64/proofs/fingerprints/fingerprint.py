#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What an exported theorem says, as two fingerprints: its statement, and every definition that the
statement unfolds to.

usage: fingerprint.py check  NAME LISTING [--records DIR]
       fingerprint.py accept NAME LISTING --commit COMMIT --reason TEXT [--records DIR]
       fingerprint.py listing --antt-core PATH ITEM INPUT...

LISTING is what `antt-core --hashes --show ITEM` prints for the theorem's terms: the content hash of
the statement, and of each definition that the statement mentions, directly or not. What only the
proof uses is not in it. `check` refuses a record that no longer matches and names what differs.
Only `accept`, with the reviewer's reason and the commit of the listing, writes a record.

A record is text: a head with the theorem, the statement's hash, the axioms, one SHA-256 over all
of these and every definition's whole hashes, the commit and the reviews, then a line for each
definition with the first 12 digits of its hashes. The whole SHA-256 decides; the short hashes only
say which definitions changed.
"""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ALLOWED = 'Prim.Axiom.lem,Prim.Axiom.ac'
HASHES = r'([0-9a-f]{64}(?: [0-9a-f]{64})*)'
SHORT = 12


def listing(antt_core, item, inputs, kernel='new'):
    done = subprocess.run([antt_core, '--kernel', kernel, '-j', '4', '--step-limit', '400000000000',
                           '--memory-limit', '32GiB', '--allow-native-ext', 'nat,char,string',
                           '--allow-axioms', ALLOWED, '--hashes', '--show', item, *inputs],
                          capture_output=True, text=True)
    if done.returncode:
        sys.exit(f'antt-core refused\n{(done.stdout + done.stderr)[-2000:]}')
    return done.stdout


def fingerprints(text):
    """The statement, the definitions below it, the axioms and the kernel's own names."""
    stated, definitions, built_in, axioms = [], {}, [], None
    for line in text.splitlines():
        if found := re.match(rf'-- content hash of the statement of (.+): {HASHES};', line):
            stated.append((found[1], found[2]))
        elif found := re.match(rf'-- content hash of (.+): {HASHES}$', line):
            definitions[found[1]] = found[2]
        elif found := re.match(r'-- also mentioned, and defined by the kernel: (.*)$', line):
            built_in = sorted(found[1].split(', '))
        elif found := re.match(r'-- it rests on .*; axioms: (.*)$', line):
            axioms = [] if found[1] == 'none' else sorted(found[1].split(', '))
    if len(stated) != 1 or axioms is None or not text.rstrip().endswith('passed'):
        sys.exit('not the whole listing of one theorem that antt-core accepted')
    return {'theorem': stated[0][0], 'statement': stated[0][1], 'definitions': definitions,
            'axioms': axioms, 'kernel names': built_in}


def short(hashes):
    return ' '.join(one[:SHORT] for one in hashes.split())


def recorded(new):
    """What a record holds of these fingerprints: the head's values and the short lines."""
    head = {'theorem': new['theorem'], 'statement': new['statement'],
            'axioms': ', '.join(new['axioms']) or 'none',
            'kernel names': ', '.join(new['kernel names']) or 'none'}
    whole = [f'{key}: {value}' for key, value in head.items()]
    whole += [f'{name} {hashes}' for name, hashes in sorted(new['definitions'].items())]
    head['listing'] = hashlib.sha256('\n'.join(whole).encode('utf-8')).hexdigest()
    return head, {name: short(hashes) for name, hashes in new['definitions'].items()}


def read_record(text):
    top, _, lines = text.partition('\n\n')
    head, reviews = {}, []
    for line in top.splitlines():
        key, _, value = line.partition(': ')
        if key == 'review':
            reviews.append(value)
        else:
            head[key] = value
    definitions = {}
    for line in lines.splitlines():
        found = re.fullmatch(rf'(.+?)((?: [0-9a-f]{{{SHORT}}})+)', line)
        if not found:
            sys.exit(f'not a line of a record: {line[:200]}')
        definitions[found[1]] = found[2].strip()
    return head, definitions, reviews


def write_record(head, definitions, reviews):
    top = [f'{key}: {value}' for key, value in head.items()]
    top += [f'review: {review}' for review in reviews]
    lines = [f'{name} {hashes}' for name, hashes in sorted(definitions.items())]
    return '\n'.join([*top, '', *lines]) + '\n'


def differences(old_head, old, head, definitions):
    """One line for each thing that is not as it was recorded."""
    found = [f'the {key} differs: {old_head.get(key)} was recorded, now {head[key]}'
             for key in ('theorem', 'statement', 'axioms', 'kernel names')
             if old_head.get(key) != head[key]]
    for name in sorted(old.keys() | definitions.keys()):
        if old.get(name) != definitions.get(name):
            how = 'is new' if name not in old else 'is gone' if name not in definitions else 'changed'
            found.append(f'the definition {name} {how}')
    if not found and old_head.get('listing') != head['listing']:
        found.append('the SHA-256 of the whole listing differs, though no short hash does')
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('check', 'accept'):
        one = commands.add_parser(command)
        one.add_argument('name')
        one.add_argument('listing', type=Path)
        one.add_argument('--records', type=Path, default=HERE)
        if command == 'accept':
            one.add_argument('--reason', required=True)
            one.add_argument('--commit', required=True)
    one = commands.add_parser('listing')
    one.add_argument('--antt-core', required=True)
    one.add_argument('item')
    one.add_argument('inputs', nargs='+')
    args = parser.parse_args(argv)
    if args.command == 'listing':
        print(listing(args.antt_core, args.item, args.inputs), end='')
        return
    record = args.records / f'{args.name}.txt'
    head, definitions = recorded(fingerprints(args.listing.read_text(encoding='utf-8')))
    old_head, old, reviews, found = {}, {}, [], ['there is no record']
    if record.is_file():
        old_head, old, reviews = read_record(record.read_text(encoding='utf-8'))
        found = differences(old_head, old, head, definitions)
    if args.command == 'accept':
        reason = ' '.join(args.reason.split())
        if not reason or not re.fullmatch(r'[0-9a-f]{7,40}', args.commit):
            sys.exit('a review needs a reason and the commit of the listing')
        args.records.mkdir(parents=True, exist_ok=True)
        record.write_text(write_record({**head, 'commit': args.commit}, definitions,
                                       [*reviews, f'{args.commit} {reason}']), encoding='utf-8')
        print('\n'.join(['accepted:', *found]))
    elif found:
        sys.exit('\n'.join([f'refused: {args.name} is not as recorded', *found]))
    else:
        print(f'{args.name}: as recorded, statement and {len(definitions)} definitions')


if __name__ == '__main__':
    main()
