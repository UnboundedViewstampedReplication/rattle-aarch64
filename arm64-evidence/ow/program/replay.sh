#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Feed a clean git archive on stdin. The two MIR checks are intentionally separate.
set -euo pipefail
export ANTT=$(realpath "${ANTT:?path to Linux AnTT}") JOBS=${JOBS:-3} LC_ALL=C
rattle=$(realpath "${RATTLE:?path to Linux Rattle}")
out=${1:?pass a fresh output directory}
mkdir "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -xf - -C "$work"
cd "$work/rattle"
export ANTT_CACHE_DIR=$work/cache
mkdir "$ANTT_CACHE_DIR" "$work/interfaces"
uname -srm
getconf PAGESIZE
sha256sum "$ANTT" "$rattle" tests/programs/cat/src/main.rt bootstrap/aarch64/proof/src/CatBytes.antt

# Exercise the source front end. This raw per-crate MIR is not verdict --mir.
(
    cd library
    crates=(core os access heap global alloc std)
    all=$(IFS=,; echo "${crates[*]}")
    dep=()
    for crate in "${crates[@]}" cat; do
        source=$crate/src/lib.rt
        if [[ $crate = cat ]]; then source=../tests/programs/cat/src/main.rt; fi
        stem=$work/interfaces/$crate
        args=(--crate-name "$crate" --library-crates "$all" --threads 1 "${dep[@]}" "$source")
        "$rattle" interface --output "$stem.rti" --codegen-output "$stem.rtc" "${args[@]}"
        if [[ $crate = cat ]]; then
            "$rattle" mir --output "$out/crate.mir" "${args[@]}"
        fi
        dep+=(--interface "$stem.rti" --codegen-interface "$stem.rtc")
    done
)
test -s "$out/crate.mir"
sha256sum "$out/crate.mir"

# Recover the linked input, then verify every part and concatenation with mirbytes.py.
mini=$PWD/bootstrap/aarch64/mini
python3 -I - "$out/linked.mir" <<'PY'
from pathlib import Path
import re
import sys
src = Path('bootstrap/aarch64/proof/src/CatBytes.antt').read_text()
parts = re.findall(r'^part_\d+ = \[ (.+?) \]$', src, re.M)
if not parts:
    raise SystemExit('missing CatBytes parts')
Path(sys.argv[1]).write_bytes(bytes(int(v) for row in parts for v in row.split(', ')))
PY
python3 -I "$mini/mirbytes.py" "$out/linked.mir" --check
sha256sum "$out/linked.mir"
bash bootstrap/mounts/generate.sh >"$out/generate.log" 2>&1
python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model >>"$out/generate.log" 2>&1
bash ../arm64-evidence/ow/theory/view.sh >"$out/view.log" 2>&1

# view.sh already applied the overlay, flat, mounts, listing and onelib steps.
# Run the remaining stock compute.sh code exactly once, including the layout iterations.
grep -q '^for d in backend proof mounts;' "$mini/compute.sh"
grep -q '^say mounts$' "$mini/compute.sh"
sed '/^for d in backend/,/^say mounts/{ /^say mounts/!d; }' "$mini/compute.sh" >"$work/compute.sh"
bash "$work/compute.sh" "$out" "$mini" >"$out/compute.log" 2>&1
cat "$out/summary.txt"
echo "81762d7af15d17ed351fe603dfc459ba7087c1554862abc0bbe4d5d10b6ad5b3  $out/cat" | sha256sum -c -
python3 -c 'import sys; sys.stdout.buffer.write(bytes(range(256))*257+b"!")' >"$work/input"
timeout 10 "$out/cat" <"$work/input" >"$work/output"
cmp "$work/input" "$work/output"
echo "copied $(wc -c <"$work/output") bytes exactly"
