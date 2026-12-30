#!/usr/bin/env python3
"""export.py AQUERY ROOT: the generated files that the proof steps of ROOT and of all below it read, one a line, as
paths below Bazel's bin folder."""
import json, sys

d = json.load(open(sys.argv[1]))
targets = {t['id']: t['label'] for t in d['targets']}
arts = {a['id']: a for a in d['artifacts']}
frags = {f['id']: f for f in d['pathFragments']}
sets = {s['id']: s for s in d['depSetOfFiles']}


def path(i):
    p = []
    while i:
        p.append(frags[i]['label'])
        i = frags[i].get('parentId')
    return '/'.join(reversed(p))


def files(ids):
    seen, todo, out = set(), list(ids), []
    while todo:
        i = todo.pop()
        if i not in seen:
            seen.add(i)
            todo += sets[i].get('transitiveDepSetIds', [])
            out += sets[i].get('directArtifactIds', [])
    return out


maker = {o: a for a in d['actions'] for o in a['outputIds']}
steps = {}
for a in d['actions']:
    name = path(arts[a['outputIds'][0]]['pathFragmentId']) if a['mnemonic'] == 'RattleLogic' else targets[a['targetId']]
    steps.setdefault(name, []).append(a)
of = {o: name for name, actions in steps.items() for a in actions for o in a['outputIds']}
todo, seen, generated = [sys.argv[2]], set(), set()
while todo:
    x = todo.pop()
    if x in seen:
        continue
    seen.add(x)
    for a in steps[x]:
        words = [path(arts[f]['pathFragmentId']) for f in files(a.get('inputDepSetIds', [])) if f not in maker]
        words += [w.rpartition('=')[2] for w in a['arguments'] if w.endswith('.hashes')]
        generated.update(w for w in words if w.startswith('bazel-out/') and not w.endswith('/rattle'))
        todo += [of[f] for f in files(a.get('inputDepSetIds', [])) if f in of and of[f] != x]
print('\n'.join(sorted(p.split('/bin/', 1)[1] for p in generated)))
