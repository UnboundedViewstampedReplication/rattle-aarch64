# SPDX-License-Identifier: Apache-2.0
"""literal.py FILE WORKTGZ SRC NAME writes SRC/NAMEHints.antt and SRC/NAMEPieces.antt: the hints of the run of make.sh that made
FILE, and FILE's own bytes as 64-bit words, cut where the run's pieces end. Neither is trusted: the checker computes every piece
again and compares. literal.py write PIECES FILE goes back from the words to the file."""
import hashlib, re, sys, tarfile
if sys.argv[1] == 'write':
    lists = {m[1]: m[2] for m in re.finditer(r'(?m)^(words_\d+_\d+|piece_\d+|pieces) = (.*)$', open(sys.argv[2]).read())}
    def words(text):
        for part in [] if text == '[]' else text.split(' ++ '):
            if part.startswith('['): yield from (int(x) for x in re.findall(r'\d+', part))
            elif part.startswith('zeros '): yield from [0] * int(part[6:])
            else: yield from words(lists[part])
    names = re.findall(r'piece_\d+', lists['pieces'])
    open(sys.argv[3], 'wb').write(b''.join(w.to_bytes(8, 'little') for name in names for w in words(lists[name])))
    sys.exit()
file, work, src, name = sys.argv[1:5]
with tarfile.open(work) as t:
    text = {re.sub(r'^\./', '', m.name): t.extractfile(m).read().decode() for m in t.getmembers()
            if m.isfile() and re.fullmatch(r'(\./)?(Count|Piece\d+|src/(Layout|Entries\d+)\.antt)', m.name)}
value = lambda module: re.search(r'(?m)^value = (.*)$', text[f'src/{module}.antt'])[1].strip()
out = ['''-- Where the run that computed the file put each part. Untrusted: the checker computes the file again with it.

from Prim.Native.Nat use ℕ
from Rattle.object.types use symbol-Runtime as R
use RattleLanguage.Types as C
from RattleLanguage.Value use Callee
from RattleMini.Item use Item, function_item, routine_item, static_item
from RattleMini.Linker.Directory use Entries, Entry, Hints, batch, entry, no_entries, split

abbrev at : Item → (offset : ℕ) → Entry
at item offset = record { item = item; offset = offset }

abbrev callee : ℕ → C.GenericArgs → Callee
callee id arguments = record { id = id; generic_args = C.from_args arguments }
''']
for n in sorted(int(m[1]) for k in text for m in [re.fullmatch(r'src/Entries(\d+)\.antt', k)] if m):
    out.append(f'abbrev entries_{n} : Entries\nentries_{n} = {value(f"Entries{n}")}\n')
out.append('abbrev pub hints : Hints\nhints = ' + re.sub(r'\bEntries(\d+)\b', r'entries_\1', value('Layout')) + '\n')
open(f'{src}/{name}Hints.antt', 'w').write('\n'.join(out))

data = open(file, 'rb').read()
lengths = [len(re.findall(r'[0-9]+', text['Piece%d' % i])) for i in range(int(text['Count']))]
assert sum(lengths) * 8 == len(data), (sum(lengths), len(data))
words = [int.from_bytes(data[i:i + 8], 'little') for i in range(0, len(data), 8)]
out = [f'''-- The file as 64-bit words, by piece. sha256 {hashlib.sha256(data).hexdigest()}

from Prim.Native.Nat use suc, zero, ℕ
from std.List use List, [], ◌++◌, ◌∷◌

abbrev zeros : ℕ → List ℕ
zeros zero = []
zeros (suc more) = 0 ∷ zeros more
''']
at = 0
for i, n in enumerate(lengths):
    piece, at, parts = words[at:at + n], at + n, []
    while piece and piece[-1] == 0: piece.pop()
    for j in range(0, len(piece), 128):
        parts.append(f'words_{i}_{j // 128}')
        out.append(f'abbrev {parts[-1]} : List ℕ\n{parts[-1]} = [ {", ".join(map(str, piece[j:j + 128]))} ]\n')
    if n > len(piece): parts.append(f'zeros {n - len(piece)}')
    out.append(f'abbrev pub piece_{i} : List ℕ\npiece_{i} = {" ++ ".join(parts) or "[]"}\n')
out.append('abbrev pub pieces : List (List ℕ)\npieces = [ ' + ', '.join(f'piece_{i}' for i in range(len(lengths))) + ' ]\n')
open(f'{src}/{name}Pieces.antt', 'w').write('\n'.join(out))
print(name, 'pieces', lengths, 'sha256', hashlib.sha256(data).hexdigest())
