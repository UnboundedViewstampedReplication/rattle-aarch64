#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Gathers what `rattle theorem` and `rattle verdict` read for a program over std, with no Bazel: the checked logic
# and library, their sources, and the two command lines that Bazel runs for tests/programs/cat. pack-release.sh
# takes the folder with --proved.
#
#   prove-release.sh FOLDER
#
# It runs after bootstrap/pack-checked.sh, with the same compiler in build/rattle. BAZEL replaces "bazel".

set -euo pipefail
cd "$(dirname "$0")/.."
bazel=${BAZEL:-bazel}
folder=$(realpath -m "$1")

rm -rf build/checked "$folder"
tar -xzf build/checked.tar.gz -C build
flags='--//bazel:rattle=//:bootstrapped --experimental_convenience_symlinks=normal'
$bazel build $flags --define checked=take //tests/programs/cat:cat.baseline
mkdir -p "$folder"
$bazel aquery $flags --output=jsonproto 'mnemonic("Rattle(Theorem|Verdict)", //tests/programs/cat:cat.baseline)' > "$folder.aquery.json"

python3 -I - "$folder.aquery.json" "$($bazel info $flags execution_root)" "$folder" <<'PY'
import json, os, re, shutil, sys
graph, execroot, out = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
parts = {p['id']: p for p in graph['pathFragments']}
def path(i):
    p = parts[i]
    return (path(p['parentId']) + '/' if p.get('parentId') else '') + p['label']
files = {a['id']: path(a['pathFragmentId']) for a in graph['artifacts']}
sets = {s['id']: s for s in graph['depSetOfFiles']}
def inputs(action):
    seen, todo, found = set(), list(action['inputDepSetIds']), []
    while todo:
        i = todo.pop()
        if i not in seen:
            seen.add(i)
            found += sets[i].get('directArtifactIds', [])
            todo += sets[i].get('transitiveDepSetIds', [])
    return {files[a] for a in found}
def short(text):
    return re.sub(r'bazel-out/[^/ =]+/bin/', 'bin/', text)
actions = {a['mnemonic']: a for a in graph['actions']}
assert set(actions) == {'RattleTheorem', 'RattleVerdict'} and len(graph['actions']) == 2, sorted(actions)
made = {files[i] for a in actions.values() for i in a['outputIds']}
for name, action in actions.items():
    program, *words = action['arguments']
    with open(f'{out}/{name[6:].lower()}.args', 'w') as f:
        f.write(''.join(short(w) + '\n' for w in words))
    for name_ in sorted(inputs(action) - made - {program}):
        source, dest = os.path.join(execroot, name_), os.path.join(out, short(name_))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isdir(source):
            shutil.copytree(source, dest, dirs_exist_ok=True)
        elif not name_.endswith('/rattle'):
            shutil.copyfile(source, dest)
PY
rm "$folder.aquery.json"
chmod -R u+rwX "$folder"
du -sh "$folder"
