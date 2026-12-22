# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# compare.py COLLECTED: evaluates what the spec makes of the bytes that Linux wrote, in the project of
# $WORK/check, and compares it with what the routine made. Exits 1 if they differ.
import os, sys
import re, subprocess
data = {}
for line in open(sys.argv[1]):
    p = line.split()
    if p[0].endswith(('_kernel', '_program')):
        data[p[0]] = [int(x) for x in p[1:]]
def nf(name):
    cmd = [os.environ.get('ANTT', 'antt'), 'nf', '--whole', 'src/Check.antt', name]
    p = subprocess.run(cmd, cwd=os.path.join(os.environ['WORK'], 'check'), capture_output=True, text=True)
    lines = (p.stdout + p.stderr).strip().split('\n')
    if p.returncode != 0:
        sys.exit('antt nf %s failed:\n%s' % (name, '\n'.join(lines[-5:])))
    return [int(x) for x in re.findall(r'\d+', p.stdout.strip().split('\n')[-1])]
different = 0
for name, key, n in [('stat_made', 'stat_program', 144), ('semid_made', 'semid_program', 104),
                     ('epoll_made', 'epoll_program', 36), ('dents_made', 'dents_program', len(data['dents_program']))]:
    made = nf(name)
    want = data[key][:n]
    print(name, 'spec', len(made), 'bytes, routine', len(want), 'bytes:', 'SAME' if made == want else 'DIFFERENT')
    if made != want:
        different = 1
        for i, (a, b) in enumerate(zip(made, want)):
            if a != b: print('  first difference at', i, a, b); break
sys.exit(different)
