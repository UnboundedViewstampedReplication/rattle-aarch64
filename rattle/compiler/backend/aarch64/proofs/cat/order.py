# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""order.py GRAPH HAVE: the cache folders of HAVE, in the order that the `cquery --output=graph` GRAPH gives their targets."""
import re, sys
edges = {}
for line in open(sys.argv[1]):
    m = re.match(r'\s*"([^ ]+) \(([^)]*)\)"(?: -> "([^ ]+) \(([^)]*)\)")?', line)
    if m:
        edges.setdefault((m[1], m[2]), [])
        if m[3]:
            edges[(m[1], m[2])].append((m[3], m[4]))
seen, targets = set(), []
sys.setrecursionlimit(100000)
def visit(node):
    seen.add(node)
    for below in edges.get(node, []):
        if below not in seen:
            visit(below)
    targets.append(node[0])
for node in edges:
    if node[0].endswith('proofs/cat:a64_cat') and node not in seen:
        visit(node)
have = [line.strip() for line in open(sys.argv[2]) if line.strip()]
out = [d for d in ('compiler/backend_logic', 'bazel/checked_linux_logic') if d in have]
for target in targets:
    if target.startswith('//') and ':' in target:
        package, name = target[2:].split(':', 1)
        for step in ('contracts', 'theorem', 'typing', 'verdict'):
            cache = '%s/%s.%s.cache' % (package, name, step)
            if cache in have and cache not in out:
                out.append(cache)
if len(out) != len(have):
    print('left out, no target of the graph names them: %s' % sorted(set(have) - set(out)), file=sys.stderr)
print('\n'.join(out))
