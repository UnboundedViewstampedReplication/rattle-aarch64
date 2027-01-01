#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# compute.sh OUT TOOLS: in rattle/ (the arm64 view composed, the overlay unpacked over it): cat's arm64 bytes from the verdict's crates, by
# bootstrap/assemble.sh's survey, layout and piece steps over Build.Whole = InstanceSource.source_of (CatWhole). TOOLS holds flat.py,
# listing.py and onelib.py. ANTT, ANTT_CACHE_DIR and JOBS come from the caller. OUT gets the file, the work folder's lists and summary.txt.
set -euo pipefail
out=$(realpath "$1") tools=$(realpath "$2") root=$PWD s=$SECONDS
say() { echo "+$((SECONDS - s))s $*"; }
export JOBS=${JOBS:-4}
for d in backend proof mounts; do [ ! -d bootstrap/aarch64/$d ] || (cd bootstrap/aarch64/$d && find . -type f -name '*.antt' -exec cp --parents {} ../../$d/ \;); done
python3 -I "$tools/flat.py" > "$out/view.log"
MOUNTS_EXTRA=modules-a64 bash bootstrap/mounts/generate.sh > "$out/mounts.log" 2>&1 || { tail -30 "$out/mounts.log"; exit 7; }
python3 -I "$tools/listing.py" >> "$out/view.log"
python3 -I "$tools/onelib.py" >> "$out/view.log"
say mounts
work=$(dirname "$root")/work; mkdir -p "$work/src"; cd "$work"
python3 -I - "$root/bootstrap" <<'P'
import json, os, sys
b = sys.argv[1]; p = json.load(open(b + '/proof/antt-project.json'))
m = {k: os.path.normpath(os.path.join(b, 'proof', v)) for k, v in p.get('mounts', {}).items()}
m['RattleMiniProof'] = b + '/proof'; m['RattleMini'] = b + '/backend'
q = dict(p, name='Build', mounts=m)
for k in ('src', 'root', 'dependencies'): q.pop(k, None)
json.dump(q, open('antt-project.json', 'w'), indent=2)
P
printf 'pub mod Whole\n' > src/Lib.antt
printf '%s\n' 'from RattleMiniProof.CatWhole use value as whole' 'from RattleMini.Source use Source' 'abbrev pub value : Source' 'value = whole' > src/Whole.antt
export imports=$root/bootstrap/imports
source "$root/bootstrap/modules.sh"
printf '%s\n' 'from RattleMiniProof.CatWhole use read' 'from RattleMiniProof.InstanceSource use ids_of' 'from RattleLanguage.Syntax use StaticId' 'from std.List use List' \
  'abbrev pub value : List StaticId' 'value = ids_of read.0.0 read.1 read.0.1' > src/Ids.antt
echo 'pub mod Ids' >> src/Lib.antt
"$ANTT" nf --whole --step-limit 400000000000 --memory-limit 8GiB src/Ids.antt value > Ids.out 2> Ids.log || { cat Ids.log; exit 3; }
say "ids: $(head -c 300 Ids.out)"
grep -oE '[0-9]+' Ids.out > statics || :
# assemble.sh as it stands, but for the x86-64 theorem block, which names x86's modules, and antt's memory limit.
python3 -I - "$root/bootstrap/assemble.sh" <<'P'
import sys
s = open(sys.argv[1]).read()
i = s.index('if [ "${RATTLE_BACKEND:-x86_64}" = x86_64 ]; then'); j = s.index('# The executable.', i)
s = s[:i] + s[j:]
s = s.replace('here=$(dirname "$(realpath "$0")")', 'here=$BOOTSTRAP')
# The arm64 linker starts Text and Data on 64 KiB (Linker/Directory.antt, segment_start): the hints must too.
a = 'text = rodata + pages(size["constant"]); data = text + pages(size["code"])'
assert s.count(a) == 1
s = s.replace(a, 'text = int((rodata + pages(size["constant"]) + 65535) / 65536) * 65536; data = int((text + pages(size["code"]) + 65535) / 65536) * 65536')
open('assemble-mini.sh', 'w').write(s)
P
python3 -I "$tools/resize.py" assemble-mini.sh
sed 's/--memory-limit 256GiB/--memory-limit 12GiB/' "$root/bootstrap/modules.sh" > modules-mini.sh
sed -i 's|source "$here/modules.sh"|source "$PWD/modules-mini.sh"|' assemble-mini.sh
BOOTSTRAP=$root/bootstrap bash assemble-mini.sh "$out/cat" 2> >(while IFS= read -r l; do say "$l"; done >&2) || {
  python3 -I "$tools/diag.py"
  for f in src/Diag*.antt; do n=$(basename $f .antt); echo "pub mod $n" >> src/Lib.antt
    echo "$n: $("$ANTT" nf --whole --step-limit 400000000000 --memory-limit 12GiB $f value 2> $n.log | tr '\n' ' ')" | tee -a "$out/diag.txt" | cut -c1-6000
    grep -m5 error $n.log || :; done
  tar czf "$out/work.tgz" items stubs statics Layout src; exit 4; }
{ echo "functions: $(grep -cE '^(code|stub) ' items)"; echo "stubs: $(wc -l < stubs)"; cat stubs; echo "pieces: $(cat Count)"
  echo "size: $(wc -c < "$out/cat")"; sha256sum "$out/cat"; } > "$out/summary.txt"
tar czf "$out/work.tgz" Count Piece* items stubs statics src/Layout.antt src
cat "$out/summary.txt"
