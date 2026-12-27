# SPDX-License-Identifier: Apache-2.0
"""project.py: run in the rattle folder of the composed ARM64 view, after the loop's modules are in loop/src. Writes the project
RattleLoop, with the mounts that the view gives the backend's proof, and loop/src/Computes.antt, one name that lets the checker
unfold everything that the small generator computes with."""
import json, os, re

project = json.load(open('bootstrap/proof/antt-project.json'))
mounts = {k: os.path.relpath(os.path.join('bootstrap/proof', v), 'loop') for k, v in project['mounts'].items()}
modules = sorted(f[:-5] for f in os.listdir('loop/src') if f.endswith('.antt') and f not in ('Lib.antt', 'Computes.antt'))
text = ''.join(open(f'loop/src/{m}.antt').read() for m in modules)
for crate in set(re.findall(r'\bRattle\.([a-z0-9_]+)\.', text)):
    assert os.path.isdir('build/mounts/' + crate), crate
    mounts['Rattle.' + crate] = '../build/mounts/' + crate
mounts['RattleMiniProof'] = '../bootstrap/proof'
# The shorthand of these tests: the usual limits, and the first state of a program without inputs.
for name, folder in [('Behavior', 'compiler/backend/refinement/behavior'), ('Machine', 'logic/semantics/machine')]:
    mounts[f'Rattle{name}Tests'] = f'../{folder}/tests'
json.dump(dict(project, name='RattleLoop', mounts=dict(sorted(mounts.items()))), open('loop/antt-project.json', 'w'), indent=2)
open('loop/src/Lib.antt', 'w').write(''.join(f'pub mod {m}\n' for m in sorted(modules + ['Computes'])))


def source(module):
    for name in sorted(mounts, key=len, reverse=True):
        if module.startswith(name + '.'):
            root = os.path.join('loop', mounts[name])
            src = json.load(open(root + '/antt-project.json')).get('src', 'src')
            path = f"{root}/{src}/{module[len(name) + 1:].replace('.', '/')}.antt"
            return path if os.path.exists(path) else None


todo, files = ['RattleMini.Linker', 'RattleMini.Program'], {}
while todo:
    module = todo.pop()
    if module in files: continue
    files[module] = source(module)
    if files[module]: todo += re.findall(r'(?m)^\s*(?:pub )?(?:from|use) ([A-Za-z][\w.]*)', open(files[module]).read())
names = []
for module, path in sorted(files.items()):
    if not path or module.startswith('std.'): continue
    inside = []  # the blocks around the line: each one's indentation, its name, and whether it is an unfoldable `mutual`
    for line in open(path):
        if not line.strip(): continue
        indent = len(line) - len(line.lstrip())
        while inside and inside[-1][0] >= indent: inside.pop()
        if block := re.match(r'\s*(?:pub )?mod ([\w_]+)', line): inside.append((indent, block[1], False))
        elif re.match(r'\s*unfoldable mutual', line): inside.append((indent, '_', True))
        elif found := re.match(r'\s*unfoldable pub (\S+) [:{]', line) or (inside and inside[-1][2] and re.match(r'\s*pub (\S+) :', line)):
            names.append('.'.join([module] + [n for _, n, _ in inside if n != '_'] + [found[1]]))
names = list(dict.fromkeys(names))
open('loop/src/Computes.antt', 'w').write(
    '-- `unfolding RattleLoop.Computes.all` lets the checker run the small generator.\n\n'
    'unfoldable pub all : Unit {0}\nunfolding\n' + ''.join(f'  {n}\n' for n in names) + 'all = tt\n')
print(len(names), 'names to compute with')
