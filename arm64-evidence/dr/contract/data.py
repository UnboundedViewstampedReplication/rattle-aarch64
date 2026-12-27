# SPDX-License-Identifier: Apache-2.0
"""The data that a certificate is about, as AnTT modules. Nothing here is trusted: a wrong module makes the checker refuse.

data.py given SOURCE ENTRY SRC [FILE]   SRC/Given.antt, with the bytes of the source and the entry's name, and the layout of FILE
data.py lowered SRC                     SRC/Lowered.antt, from what `antt nf` prints of Lowering's `value`
data.py readings SOURCE ENTRY SRC       SRC/Readings.antt, where AnTT itself reads the text of clauses beside the certificate's reader
"""
import re, struct, sys

HEAD = '-- SPDX-License-Identifier: Apache-2.0\n\n'


def numbers(text):
    data = [str(b) for b in text]
    return '[\n' + ',\n'.join('  ' + ', '.join(data[i:i + 28]) for i in range(0, len(data), 28)) + ' ]'


def given(source, entry, src, file=None):
    bounds = dict(text=0, variables=0, zeros=0, end=0, align=65536)
    if file:  # its three loadable segments are the headers and constants, the text, and the variables
        elf = open(file, 'rb').read()
        loads = [segment for i in range(struct.unpack_from('<H', elf, 56)[0])
                 for segment in [struct.unpack_from('<IIQQQQQQ', elf, 64 + 56 * i)] if segment[0] == 1]
        bounds = dict(text=loads[1][3], variables=loads[2][3], zeros=loads[2][3] + loads[2][5],
                      end=loads[2][3] + loads[2][6], align=loads[1][7])
    open(src + '/Given.antt', 'w').write(HEAD + f'''-- What the certificate is about: the bytes of a source file and the name of its entry function.

from Prim.Native.Nat use ℕ
from Rattle.link.specs.Internal.Elf use Bounds
from std.List use List, [], ◌∷◌

abbrev pub source : List ℕ
source = {numbers(open(source, 'rb').read())}

-- `{entry}`
abbrev pub entry : List ℕ
entry = {numbers(entry.encode())}

-- Where the parts of the executable file lie, by its own header. The checker compares the header with this.
abbrev pub bounds : Bounds
bounds = record {{ {'; '.join(f'{k} = {v}' for k, v in bounds.items())} }}
''')


def lowered(src):
    out = sys.stdin.read().strip().splitlines()[-1]
    found = re.fullmatch(r'RattleReference\.Prelude\.Actions\.accepted \((record \{.*\}), record \{\}\)', out)
    if not found: sys.exit(re.sub(r'(\w+\.)+(?=\w)', '', out)[:300])
    text = found[1].replace('RattleLanguage.Syntax.', 'Mir.').replace('BoundImage.Contract.', 'Contract.')
    text = re.sub(r'\bstd\.(Bool|Option|List)\.', '', text)
    assert '…' not in text and not re.search(r'\b(Rattle|std|BoundImage|Prim|native)\w*\.', text)
    for part, indent in [(' ∷ (', 2), ('; variables', 6), ('; body', 6), ('; entry', 2), ('; contract', 2)]:
        text = text.replace(part, '\n' + ' ' * indent + part.strip())
    open(src + '/Lowered.antt', 'w').write(HEAD + '''-- The program and the contract that the reference front end reads from the source. A hint: `is_read` in the certificate has
-- the checker read the source again and compare.

use BoundImage.Contract as Contract
from BoundImage.Front use Program
use RattleLanguage.Syntax as Mir
from std.Bool use false, true
from std.List use [], ◌∷◌
from std.Option use none

abbrev pub program : Program
program = ''' + text + '\n')


# The reader must take the first of these as AnTT does, and refuse the others.
TAKEN = ['result ≡ 42', '42 ≡ result', 'result ≢ 0', 'result < 43', '41 < result', 'result ≤ 42', 'result * 2 + 1 ≡ 85',
         '1 + 2 * result % 5 ≡ 5', 'result - 2 - 3 ≡ 37', '100 - result * 2 + 4 ≤ 20', 'result % 5 * 21 ≡ 42',
         '5 < result × result % 8 ≡ 2', 'result ≢ 1 + 1 × result ≡ 3 * 14']
REFUSED = ['', 'result', 'result ≡', 'result == 42', 'result ≡ x', 'result ≡ 4x', '(result) ≡ 42', 'result ≡ 42 -- so',
           'result ≡ 42 ≡ 42', 'result ≡ 42 ⊎ result ≡ 7', 'result ≢ 1 × result ≢ 2 × result ≡ 42', 'result ≥ 42', 'result ≡ 42 ×', 'results ≡ 42']


def readings(source, entry, src):
    text = open(source, encoding='utf-8').read()
    own = re.search(r'\bfn ' + re.escape(entry) + r'\(\)[^{]*\bensures (\{[^{}]*\})', text)
    out = [HEAD + '''-- The same text twice: as bytes for the certificate's reader of clauses, and as it stands for AnTT's own parser.

from BoundImage.Contract use Clause, Holds, read_clause
from BoundImage.Lowered use program
from Prim.Native.Nat use ℕ, ◌%◌, ◌*◌, ◌+◌, ◌-◌, ◌<◌, ◌≤◌
from std.List use [], ◌∷◌
from std.Logic use ◌≢◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

abbrev meaning : Option Clause → (result : ℕ) → Type 0
meaning (some clause) result = Holds clause result
meaning none _ = ⊥
''']
    if own: out.append(f'-- The entry\'s own clause.\npub own_clause : (result : ℕ) → Holds program.contract.ensures result ≡ ({own[1][1:-1].strip()})\n'
                       'own_clause _ = refl\n')
    for i, it in enumerate(TAKEN):
        out.append(f'pub taken_{i} : (result : ℕ) → meaning (read_clause {numbers(("{ " + it + " }").encode())}) result ≡ ({it})\ntaken_{i} _ = refl\n')
    for i, it in enumerate(REFUSED):
        out.append(f'-- {it}\npub refused_{i} : read_clause {numbers(("{ " + it + " }").encode())} ≡ none\nrefused_{i} = refl\n')
    open(src + '/Readings.antt', 'w').write('\n'.join(out))


if __name__ == '__main__':
    {'given': given, 'lowered': lowered, 'readings': readings}[sys.argv[1]](*sys.argv[2:])
