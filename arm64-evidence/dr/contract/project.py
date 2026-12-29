# SPDX-License-Identifier: Apache-2.0
"""project.py: run in the rattle folder of the tree that ../../loop/view.sh made, after the modules of theory are in contract/src
and DR03's in closed/src. Writes the projects ClosedImage and BoundImage, and contract/src/Reads.antt, one name that lets the
checker unfold everything that Rattle's reference front end computes with."""
import json, os, pathlib, re, shutil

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


def under_second_name(folder, sources, renames):
    """A library of the compiler's own x86-64 files, made now, with only the names that they are imported by changed. Every
    one of them must still be there."""
    shutil.copytree(sources, folder + '/src/specs')
    os.rename(folder + '/src/specs/Lib.antt', folder + '/src/specs.antt')
    open(folder + '/src/Lib.antt', 'w').write('pub mod specs\n')
    found = dict.fromkeys(renames, 0)
    for path in pathlib.Path(folder, 'src').rglob('*.antt'):
        text = path.read_text()
        for old, new in renames.items():
            text, count = re.subn(rf'\b{re.escape(old)}\.', new + '.', text)
            found[old] += count
        path.write_text(text)
    if not all(found.values()): raise SystemExit(f'{sources}: a name to change is gone: {found}')


second = {'Rattle.x86_linux': '../x86linux', 'Rattle.x86_chip': '../x86chip'}
renames = {'Rattle.linux': 'Rattle.x86_linux', 'Rattle.x86_processor': 'Rattle.x86_chip'}
under_second_name('x86linux', 'compiler/backend/refinement/linux/specs', renames)
under_second_name('x86chip', 'compiler/backend/refinement/x86/specs', {'Rattle.x86_processor': 'Rattle.x86_chip'})
linux = json.load(open('build/mounts/linux/antt-project.json'))['mounts']
for folder, name, mine, under in [('x86linux', 'X86Linux', 'Rattle.x86_linux', ['Rattle.x86_chip']),
                                  ('x86chip', 'X86Chip', 'Rattle.x86_chip', [])]:
    theirs = {k: os.path.relpath(os.path.join('build/mounts/linux', v), folder) for k, v in linux.items() if k != 'Rattle.linux'}
    seen = {k: os.path.relpath(os.path.join('contract', v), folder)
            for k, v in {**loop['mounts'], **{k: second[k] for k in under}}.items()}
    json.dump(dict(loop, name=name, mounts=dict(sorted({**theirs, **seen, mine: '.'}.items()))),
              open(folder + '/antt-project.json', 'w'), indent=2)

write('closed', 'ClosedImage')
write('contract', 'BoundImage', {**own, **second, 'RattleLinuxDescriptors': '../logic/linux/descriptors'})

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
