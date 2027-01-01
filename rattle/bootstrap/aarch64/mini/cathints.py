#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# cathints.py WORKTGZ SRC: SRC/CatHints.antt, the hints of the run that computed the file, as one module.
# Untrusted: the checker refuses wrong ones.
import re, sys, tarfile

with tarfile.open(sys.argv[1]) as t:
    text = {}
    for m in t.getmembers():
        if m.isfile() and re.fullmatch(r'(\./)?src/(Layout|Entries\d+)\.antt', m.name) and m.size:
            text[m.name.split('/')[-1][:-5]] = t.extractfile(m).read().decode()
head, body = text['Layout'].split('abbrev pub value', 1)
out = '-- The hints of the run that computed cat. Untrusted.\n\n' + re.sub(r'(?m)^from Build\..*\n', '', head).rstrip() + '\n\n'
for n in sorted((k for k in text if k != 'Layout'), key=lambda k: int(k[7:])):
    value = text[n].split('abbrev pub value : Entries\nvalue = ', 1)[1].rstrip()
    out += f'unfoldable pub entries_{n[7:]} : Entries\nentries_{n[7:]} = {value}\n\n'
value = body.split('\nvalue = ', 1)[1].rstrip()
out += 'unfoldable pub hints : Hints\nhints = ' + re.sub(r'\bEntries(\d+)\b', r'entries_\1', value) + '\n'
open(sys.argv[2] + '/CatHints.antt', 'w').write(out)
