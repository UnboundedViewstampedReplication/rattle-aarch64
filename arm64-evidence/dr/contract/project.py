# SPDX-License-Identifier: Apache-2.0
"""project.py: run in the rattle folder of the tree that ../../loop/view.sh made, after the modules of theory are in contract/src
and DR03's in closed/src. Writes the projects ClosedImage and BoundImage, and contract/src/Reads.antt, one name that lets the
checker unfold everything that Rattle's reference front end computes with."""
import json, os, re

loop = json.load(open('loop/antt-project.json'))
reference = json.load(open('reference/antt-project.json'))['mounts']


def write(folder, name, more={}):
    modules = {f[:-5] for f in os.listdir(folder + '/src') if f.endswith('.antt')} - {'Lib'} | ({'Reads'} if more else set())
    json.dump(dict(loop, name=name, mounts=dict(sorted({**loop['mounts'], **more}.items()))),
              open(folder + '/antt-project.json', 'w'), indent=2)
    open(folder + '/src/Lib.antt', 'w').write(''.join(f'pub mod {m}\n' for m in sorted(modules)))


own = {'RattleReference': '../reference', 'RattleLoop': '../loop', 'ClosedImage': '../closed'}
for name in ['Rattle.syntax.specs', 'Rattle.syntax.types', 'Rattle.body.specs', 'RattleTypeCheck']:
    own[name] = os.path.relpath(os.path.join('reference', reference[name]), 'contract')
write('closed', 'ClosedImage')
write('contract', 'BoundImage', own)

mounts = {**loop['mounts'], **own}


def source(module):
    for name in sorted(mounts, key=len, reverse=True):
        if module.startswith(name + '.'):
            root = os.path.join('contract', mounts[name])
            src = json.load(open(root + '/antt-project.json')).get('src', 'src')
            path = f"{root}/{src}/{module[len(name) + 1:].replace('.', '/')}.antt"
            return path if os.path.exists(path) else None


todo, files = ['RattleReference.Program.Crates'], {}
while todo:
    module = todo.pop()
    if module in files: continue
    files[module] = source(module)
    if files[module]:
        todo += re.findall(r'(?m)^\s*(?:unfoldable )?(?:pub )?(?:from|use) ([A-Za-z][\w.]*)', open(files[module]).read())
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
open('contract/src/Reads.antt', 'w').write(
    '-- `unfolding BoundImage.Reads.all` lets the checker run the reference front end.\n\n'
    'unfoldable pub all : Unit {0}\nunfolding\n' + ''.join(f'  {n}\n' for n in names) + 'all = tt\n')
print(len(names), 'names to read with')
