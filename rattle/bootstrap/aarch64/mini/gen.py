# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""gen.py FILE WORKTGZ SRC: SRC/F0Pieces.antt, the file's own bytes as words, cut where the printed pieces of the run end."""
import hashlib, re, sys, tarfile
file, work, src = sys.argv[1:4]
data = open(file, 'rb').read()
with tarfile.open(work) as t:
    text = {m.name.lstrip('./'): t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile() and re.fullmatch(r'(\./)?(Count|Piece\d+)', m.name)}
count = int(text['Count'])
lengths = [len(re.findall(r'[0-9]+', text['Piece%d' % i])) for i in range(count)]
assert sum(lengths) * 8 == len(data), (sum(lengths), len(data))
words = [int.from_bytes(data[i:i + 8], 'little') for i in range(0, len(data), 8)]
pieces, at = [], 0
for n in lengths:
    pieces.append(words[at:at + n]); at += n
def chain(name, ws, out):
    parts = []
    for i in range(0, len(ws), 128):
        parts.append('%s_%d' % (name, len(parts)))
        out.append('unfoldable pub %s : List ℕ\n%s = %s[]\n' % (parts[-1], parts[-1], ''.join('%d ∷ ' % w for w in ws[i:i + 128])))
    level = 0
    while len(parts) > 1:
        above = []; level += 1
        for i in range(0, len(parts), 2):
            if i + 1 == len(parts): above.append(parts[i]); continue
            above.append('%s_%d_%d' % (name, level, i))
            out.append('unfoldable pub %s : List ℕ\n%s = %s ++ %s\n' % (above[-1], above[-1], parts[i], parts[i + 1]))
        parts = above
    out.append('unfoldable pub %s : List ℕ\n%s = %s\n' % (name, name, parts[0] if parts else '[]'))
big = max(range(count), key=lambda i: lengths[i])
bad = list(pieces[big]); bad[len(bad) // 2] ^= 1
out = ['-- cat\'s executable, byte for byte, as words. `bad` is its largest piece with one bit changed.\n\nfrom Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌, ◌++◌\n']
for i, p in enumerate(pieces): chain('disk%d' % i, p, out)
chain('bad', bad, out)
for name, b in (('disks', None), ('baddisks', big)):
    out.append('unfoldable pub %s : List (List ℕ)\n%s = %s[]\n' % (name, name, ''.join('%s ∷ ' % ('bad' if i == b else 'disk%d' % i) for i in range(count))))
open(src + '/F0Pieces.antt', 'w').write('\n'.join(out))
print('bytes', len(data), 'pieces', lengths, 'changed piece', big, 'file sha256', hashlib.sha256(data).hexdigest())
