#!/usr/bin/env python3
"""replay.py WORK STORE KIT [TARGET...]: replays Bazel's proof steps of the targets (the compiler and its CLI if none
is named), and of all they need, with the compiler of an installed Mac kit, one crate at a time. WORK is what
export.sh writes. STORE/table.tsv gets a row per crate. A second run goes on after the passed crates, and redoes a
passed one only if a later crate needs a file of it that was dropped.

It waits between crates while the Mac runs on battery, runs the steps at nice 15, stops a step over 24 GB of memory
and stops under 17 GB of free disk. RO16_KEEP=1 drops and compresses nothing."""
import hashlib, json, os, shutil, signal, subprocess, sys, time

FLOOR, LIMIT = 17 * 2**30, 24 * 10**9
KEEP = os.environ.get('RO16_KEEP') == '1'
PROOFS = os.environ.get('RO16_PROOFS')  # plant.sh: a proofs/Lib.antt for a root that has none
os.nice(max(0, 15 - os.nice(0)))  # the prover runs at nice 15
if len(sys.argv) < 4:
    sys.exit(__doc__)
work, store, kit = (os.path.abspath(p) for p in sys.argv[1:4])
roots = sys.argv[4:] or ['//compiler/cli/rattle:rattle.crate']
query, src = os.path.join(work, 'aquery.json'), os.path.join(work, 'src/rattle')
compiler = os.path.join(kit, 'bin/rattle-host')
d = json.load(open(query))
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
        if i in seen:
            continue
        seen.add(i)
        todo += sets[i].get('transitiveDepSetIds', [])
        out += sets[i].get('directArtifactIds', [])
    return out


def short(i):
    return path(arts[i]['pathFragmentId']).split('/bin/', 1)[-1]


maker = {o: a for a in d['actions'] for o in a['outputIds']}


def name(a):
    return short(a['outputIds'][0]) if a['mnemonic'] == 'RattleLogic' else targets[a['targetId']]


steps = {}
for a in d['actions']:
    steps.setdefault(name(a), {})[tuple(a['arguments'])] = a
inputs = {}


def reads(x):
    """The files of other crates and logics that x's steps read, with the crate that makes each."""
    if x not in inputs:
        inputs[x] = {short(f): name(maker[f]) for a in steps[x].values()
                     for f in files(a.get('inputDepSetIds', [])) if f in maker and name(maker[f]) != x}
    return inputs[x]


order, seen = [], set()


def visit(x):
    if x in seen:
        return
    seen.add(x)
    for y in sorted(set(reads(x).values())):
        visit(y)
    order.append(x)


for r in roots:
    visit(r)
logic = {x for x in order if any(a['mnemonic'] == 'RattleLogic' for a in steps[x].values())}


def outputs(x):
    return sorted({short(o) for a in steps[x].values() for o in a['outputIds']})


def here(p):
    return os.path.join(store, p)


def local(word):
    if word.endswith('/bin/rattle'):
        return compiler
    head, eq, tail = word.rpartition('=')
    if tail.startswith('bazel-out/'):
        tail = here(tail.split('/bin/', 1)[1])
    if tail.startswith('external/'):  # the two generated logic trees, as Bazel made them
        tail = os.path.join(work, 'ct', tail)
    return head + eq + tail


def free():
    s = os.statvfs('/')
    return s.f_bavail * s.f_frsize


def pack(p):
    """macOS file compression: the same bytes to a reader, about a fifth of the space."""
    for folder, _, names in os.walk(p) if os.path.isdir(p) else [(os.path.dirname(p), [], [os.path.basename(p)])]:
        for n in names:
            f = os.path.join(folder, n)
            if os.path.islink(f) or not os.path.isfile(f) or os.stat(f).st_flags & 0x20:
                continue
            subprocess.run(['/usr/bin/ditto', '--nocache', '--noclone', '--hfsCompression', f, f + '.packed'], check=True)
            os.replace(f + '.packed', f)


def size(p):
    """Bytes on disk."""
    if os.path.isdir(p):
        return sum(size(os.path.join(p, n)) for n in os.listdir(p))
    return os.stat(p).st_blocks * 512 if os.path.isfile(p) else 0


def on_battery():
    return "'Battery Power'" in subprocess.run(['/usr/bin/pmset', '-g', 'batt'], capture_output=True, text=True).stdout


def step(words):
    """Runs one step. Returns (word for a failure or None, seconds, largest memory seen, log)."""
    start, peak, why = time.time(), 0, None
    with open(here('last.log'), 'w') as log:
        job = subprocess.Popen(['/usr/bin/time', '-l'] + words, cwd=src, stdout=log, stderr=log, start_new_session=True)
        while job.poll() is None:
            rows = subprocess.run(['/bin/ps', '-axo', 'pgid=,rss='], capture_output=True, text=True).stdout
            now = sum(int(rss) * 1024 for pgid, rss in (r.split() for r in rows.splitlines()) if int(pgid) == job.pid)
            peak = max(peak, now)
            why = 'memory' if now > LIMIT else 'disk' if free() < FLOOR else None
            if why:
                os.killpg(job.pid, signal.SIGKILL)
                job.wait()
                break
            time.sleep(1)
    text = open(here('last.log'), errors='replace').read()
    for line in text.splitlines():
        if 'maximum resident set size' in line:
            peak = max(peak, int(line.split()[0]))
    if job.returncode and not why:
        why = 'refused' if 'error' in text else 'crash'
    return why, time.time() - start, peak, text


if not os.path.exists(store):  # the files that Bazel's other actions generate
    shutil.copytree(os.path.join(work, 'gen'), store)
table = here('table.tsv')
done = {}
if os.path.exists(table):
    done = {l.split('\t')[0]: l.split('\t')[1] for l in open(table) if not l.startswith('#')}
else:
    digest = hashlib.sha256(open(compiler, 'rb').read()).hexdigest()
    version = json.load(open(os.path.join(kit, 'BUILDINFO.json')))['source']
    mac = subprocess.check_output(['/usr/bin/sw_vers', '-productVersion'], text=True).strip()
    build = subprocess.check_output(['/usr/bin/sw_vers', '-buildVersion'], text=True).strip()
    with open(table, 'w') as out:
        commit = open(os.path.join(work, 'COMMIT')).read().strip()
        out.write(f"# proof steps of the crates at {commit}, replayed on macOS arm64 for their arm64 target, aarch64-linux\n"
                  f"# macOS {mac}, build {build}\n"
                  f"# kit built from {version[:10]}, its compiler bin/rattle-host sha256 {digest}\n"
                  f"# crate\tresult\tseconds\tGB memory\tGB written\tGB kept on disk\n")
todo = {x for x in order if done.get(x) != 'pass'}
for x in reversed(order):
    if x in todo:
        todo |= {y for p, y in reads(x).items() if y not in todo and not os.path.exists(here(p))}
for x in order:
    if x not in todo:
        continue
    if free() < FLOOR:
        sys.exit(f'stopped before {x}: under 17 GB free')
    if on_battery():
        print(f'on battery: waits before {x}', flush=True)
        while on_battery():
            time.sleep(60)
        print('mains power is back', flush=True)
    bad = sorted({y for y in reads(x).values() if done.get(y) != 'pass'})
    result, seconds, memory = 'blocked by ' + ' '.join(bad) if bad else 'pass', 0.0, 0
    rank = {'RattleLogic': 0, 'RattleInterface': 1, 'RattleContracts': 2, 'RattleTheorem': 3, 'RattleTyping': 4}
    for a in [] if bad else sorted(steps[x].values(), key=lambda a: rank[a['mnemonic']]):
        words = a['arguments']
        made = [here(short(o)) for o in a['outputIds']]
        for o in made:
            os.makedirs(os.path.dirname(o), exist_ok=True)
        if words[0].endswith('bash'):  # a logic on top of another: its script copies the base's first
            script = words[2]
            if 'cp -RL ' in script:
                base = script.split('cp -RL ')[1].split('/. ')[0]
                subprocess.run(['/bin/cp', '-RL', local(base) + '/.', made[0]], check=True)
            words = [script.split('exec ')[1].split(' "$@"')[0]] + words[4:]
        words = [local(w) for w in words]
        if PROOFS and x in roots and a['mnemonic'] == 'RattleTheorem':
            words += ['--antt', 'Lib.antt=' + PROOFS]
        why, s, m, text = step(words)
        seconds, memory = seconds + s, max(memory, m)
        if why == 'disk':
            sys.exit(f'stopped in {x}: under 17 GB free; no row written, the next run redoes it')
        if why:
            result = f"fail {a['mnemonic'][6:]} ({why})"
            open(here(x.strip('/').replace('/', '_') + '.log'), 'w').write(text)
            break
    made = [here(p) for p in outputs(x)]
    written = sum(os.path.getsize(p) for p in made if os.path.isfile(p))
    if result == 'pass' and not KEEP:  # theorem and typing: no later crate reads them
        for p in made:
            if p.endswith(('.theorem', '.typing')) and os.path.exists(p) and x not in roots:
                os.remove(p)
        for p in made:  # the compiler's own step caches beside an output: no later crate reads them
            shutil.rmtree(p + '.cache', ignore_errors=True)
            if p.endswith('.cache'):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                pack(p)
    kept = sum(size(p) for p in made if os.path.exists(p))
    done[x] = result.split()[0]
    with open(table, 'a') as out:
        row = f'{x}\t{result}\t{seconds:.0f}\t{memory / 1e9:.2f}\t{written / 1e9:.3f}\t{kept / 1e9:.3f}'
        out.write(row + '\n')
    print(x, result, f'{seconds:.0f} s', f'{memory / 1e9:.2f} GB', f'{written / 1e9:.3f} GB written', f'{kept / 1e9:.3f} kept', flush=True)
    # A crate's files go once every crate that reads them has passed.
    for y in [] if KEEP else set(reads(x).values()) - logic - set(roots):
        users = [u for u in order if y in reads(u).values()]
        if all(done.get(u) == 'pass' for u in users):
            for p in outputs(y):
                if os.path.isdir(here(p)):
                    shutil.rmtree(here(p))
                elif os.path.exists(here(p)):
                    os.remove(here(p))
