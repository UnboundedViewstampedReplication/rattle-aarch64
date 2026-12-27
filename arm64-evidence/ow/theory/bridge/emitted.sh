#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run in a private rattle/ view with the bridge's check.sh prerequisites.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
test -s "$proof/Allowed.antt"
scalar="$here/../../ordering/emission/result.txt"
cas="$here/../../services/proof/cas/emission/result.txt"
python3 -I - "$here/Emitted.antt" "$scalar" "$cas" <<'PY'
from pathlib import Path
import re
import sys

source, scalar_path, cas_path = map(Path, sys.argv[1:])
def receipt(path):
    lines = path.read_text().splitlines()
    if lines[1:-1] != (path.parent / 'expected').read_text().splitlines() or not lines[-1].startswith('PASS '):
        raise SystemExit(f'{path} does not match the passing probe listing')
    return {row.split()[0]: row.split()[1:] for row in lines[1:-1]}

scalar, cas = receipt(scalar_path), receipt(cas_path)
words = dict(re.findall(r'^word (\w+) = 0x([0-9A-Fa-f]{8})$', source.read_text(), re.M))
observed = {
    'ldarb': scalar['load1'][0],
    'stlrb': scalar['store1'][0],
    'quick_cas': cas['quick1'][2],
    'indexed_cas': cas['indexed1'][2],
    'dmb': scalar['load2'][4],
}
if observed != {name: word.lower() for name, word in words.items()}:
    raise SystemExit(f'Emitted.antt disagrees with probe words {observed}')
if cas['based1'][2] != observed['quick_cas']:
    raise SystemExit('base and Quick CAS words differ')
for access in ['load', 'store']:
    for size in [2, 4, 8]:
        for pos in [4, 6]:
            if scalar[access + str(size)][pos] != observed['dmb']:
                raise SystemExit('different barrier in fallback')
print('PASS receipt words', ' '.join(f'{name}={value}' for name, value in observed.items()))
PY
cp "$here"/{WordBridge,Emitted}.antt "$proof/"
for name in WordBridge Emitted; do
    grep -qx "pub mod $name" "$proof/Lib.antt" || echo "pub mod $name" >> "$proof/Lib.antt"
done
sha256sum "${ANTT:?path to antt}" "$proof"/{Emitted,WordBridge}.antt "$scalar" "$cas"
"$ANTT" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB "$proof/Emitted.antt"
