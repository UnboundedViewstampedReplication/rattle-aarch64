# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# gen_check.py COLLECTED OUT: writes an AnTT module that has the bytes that Linux wrote and the ones that
# the spec makes of them.
import sys
import re
data = {}
for line in open(sys.argv[1]):
    parts = line.split()
    if parts[0].endswith(('_kernel', '_program')):
        data[parts[0]] = [int(x) for x in parts[1:]]
def lst(name):
    return '[ ' + ', '.join(str(x) for x in data[name]) + ' ]'
out = '''-- Generated: the spec of A64Translate against what the routines made on this machine.
from A64Translate.Dents use old_buffer_byte
from A64Translate.Epoll use event_byte
from A64Translate.Moves use translate
from A64Translate.Semid use semid_moves
from A64Translate.Stat use stat_moves
from Prim.Native.Nat use ℕ, suc, zero
from native.List use get_or
from std.List use List, [], ◌++◌, ◌∷◌

at : List ℕ → ℕ → ℕ
at list i = get_or list i 0

render : (n : ℕ) → (ℕ → ℕ) → List ℕ
render zero f = []
render (suc n) f = render n f ++ [ f n ]

stat_kernel : List ℕ
stat_kernel = %s

semid_kernel : List ℕ
semid_kernel = %s

epoll_kernel : List ℕ
epoll_kernel = %s

dents_kernel : List ℕ
dents_kernel = %s

stat_made : List ℕ
stat_made = render 144 (translate stat_moves (at stat_kernel))

semid_made : List ℕ
semid_made = render 104 (translate semid_moves (at semid_kernel))

epoll_made : List ℕ
epoll_made = render 36 (event_byte 3 (at epoll_kernel))

dents_made : List ℕ
dents_made = render %d (old_buffer_byte %d 0 %d (at dents_kernel))
''' % (lst('stat_kernel'), lst('semid_kernel'), lst('epoll_kernel'), lst('dents_kernel'),
       len(data['dents_kernel']), len(data['dents_kernel']), len(data['dents_kernel']))
open(sys.argv[2], 'w').write(out)
