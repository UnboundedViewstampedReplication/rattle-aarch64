#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Record two release surfaces and prepare a review list without modifying a tracker."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re

PORTS = ('ours', 'mpe')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError(f'{path}: duplicate key')
        return obj
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def capture(pins, folders):
    datetime.date.fromisoformat(pins['date'])
    result = {'date': pins['date'], 'host': pins['host'], 'sdk': pins['sdk']}
    for port in PORTS:
        meta, folder = pins[port], folders[port]
        if (not re.fullmatch('[a-f0-9]{40}', meta['source'])
                or not re.fullmatch('[a-f0-9]{64}', meta['sha256'])
                or not meta['version'] or not meta['formula']):
            raise ValueError(f'{port}: incomplete release pin')
        texts = {}
        for file in sorted(folder.glob('*.txt')):
            text = file.read_text(encoding='utf-8')
            if not text.strip():
                raise ValueError(f'{file}: empty help output')
            texts[file.stem] = text
        if not texts:
            raise ValueError(f'{folder}: no recorded help')
        notes = folder / 'features.json'
        features = read(notes) if notes.exists() else {}
        if not isinstance(features, dict) or not all(
                k.strip() and isinstance(v, str) and v.strip() for k, v in features.items()):
            raise ValueError(f'{folder}: expected feature names and nonempty descriptions')
        result[port] = dict(pin=meta, help=texts, features=features)
    return result


def surface(record):
    found = {f'feature {key}': v for key, v in record['features'].items()}
    for cmd, text in record['help'].items():
        if text.strip() == '[absent]':
            continue
        found[cmd] = True
        for flag in re.findall(r'(?<![\w-])--[a-zA-Z0-9][\w-]*', text):
            found[f'{cmd} {flag}'] = True
        for choices in re.findall(r'\{([\w-]+(?:,[\w-]+)+)\}', text):
            for name in choices.split(','):
                found[f'{cmd} {name}'] = True
    return found


def delta(before, after, links, accepted):
    if (datetime.date.fromisoformat(after['date']) <
            datetime.date.fromisoformat(before['date'])):
        raise ValueError('release evidence runs backwards')
    if not isinstance(links, dict) or not all(isinstance(v, list) and v for v in links.values()):
        raise ValueError('expected a mapping to nonempty lists of row IDs')
    if not isinstance(accepted, list) or not all(isinstance(i, str)
            for i in [*accepted, *(i for ids in links.values() for i in ids)]):
        raise ValueError('expected lists of string IDs')
    old, new, text_changes, changed, affected = {}, {}, [], [], set()
    for port in PORTS:
        prior, current = before[port], after[port]
        missing = prior['help'].keys() - current['help'].keys()
        if missing:
            raise ValueError(f'{port}: missing observation for {sorted(missing)}')
        text_changes.extend([port, cmd] for cmd, text in current['help'].items()
                            if prior['help'].get(cmd) != text)
        old[port], new[port] = surface(prior), surface(current)
        for key in sorted(old[port].keys() | new[port].keys()):
            was, now = old[port].get(key), new[port].get(key)
            if was != now:
                ids = links.get(key, [])
                changed.append(dict(port=port, key=key, before=was, after=now, rows=ids))
                affected.update(ids)
    candidates = sorted({c['key'] for c in changed if not c['rows'] and
                         c['key'] in new['mpe'] and
                         new['ours'].get(c['key']) != new['mpe'][c['key']]})
    return dict(from_date=before['date'], to_date=after['date'],
                releases={p: [before[p]['pin'], after[p]['pin']] for p in PORTS},
                environment_changed=any(before[k] != after[k] for k in ('host', 'sdk')),
                review_help=text_changes, changes=changed,
                reopen=sorted(affected.intersection(accepted)),
                already_open=sorted(affected.difference(accepted)),
                add=[dict(key=k, observation=new['mpe'][k]) for k in candidates])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='operation', required=True)
    capture_args = commands.add_parser('capture')
    diff_args = commands.add_parser('diff')
    for command, args in [(capture_args, ('pins', *PORTS)),
                          (diff_args, ('before', 'after', 'links', 'accepted'))]:
        for arg in (*args, 'output'):
            command.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        if args.operation == 'capture':
            report = capture(read(args.pins), vars(args))
        else:
            inputs = ('before', 'after', 'links', 'accepted')
            files = [vars(args)[key] for key in inputs]
            report = delta(*(read(f) for f in files))
            report['sha256'] = {key: sha(f.read_bytes()) for key, f in zip(inputs, files)}
        with args.output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, sort_keys=True, indent=2)
            stream.write('\n')
        print(sha(args.output.read_bytes()), args.output)
    except (OSError, KeyError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
