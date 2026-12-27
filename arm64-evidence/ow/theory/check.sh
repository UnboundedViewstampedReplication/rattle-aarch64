#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# A private source copy, no Bazel build, no existing proof objects.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
out=${1:?pass a fresh output directory}
mkdir "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$root"
git rev-parse HEAD | tee "$out/revision"
git archive HEAD rattle antt/lib antt/port antt/third_party x86-model arm64-evidence/ow/theory \
    arm64-evidence/ow/ordering/fragment/src/{History,Order,DAG,Replay,Linear}.antt |
    tar -xf - -C "$work"
here=$work/arm64-evidence/ow/theory
cd "$work/rattle"
export ANTT_CACHE_DIR="$work/empty" LC_ALL=C
mkdir "$ANTT_CACHE_DIR"
bash bootstrap/mounts/generate.sh >"$out/generate.log" 2>&1
python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model >>"$out/generate.log" 2>&1
bash "$here/view.sh" >"$out/view.log" 2>&1
bash "$here/finite.sh"
bash "$here/graph.sh"
cp "$here"/{Construct,Events}.antt bootstrap/proof/src/
printf 'pub mod Construct\npub mod Events\n' >>bootstrap/proof/src/Lib.antt
python3 -I bootstrap/aarch64/mini/onelib.py >>"$out/view.log" 2>&1
args=(check --step-limit 400000000000 --memory-limit 11GiB -j "${JOBS:-7}")
"$antt" --version | tee "$out/check.log"
sha256sum "$antt" bootstrap/proof/src/{Construct,Events,Finite,OWHistory,OWOrder,Graph,OWDAG,OWReplay,OWLinear}.antt | tee -a "$out/check.log"
for file in Construct Graph Finite Events; do
    "$antt" "${args[@]}" --no-cache "bootstrap/proof/src/$file.antt" 2>&1 | tee -a "$out/check.log"
    grep -Eq "$file.antt: [1-9][0-9]* declaration.* 0 rejected, 0 with holes" "$out/check.log"
done
if grep -E 'ON TRUST|[1-9][0-9]* with holes|^axiom ' "$out/check.log"; then exit 1; fi

# Mutate only this private view. Refusal must be for the intended type.
refuse() {
    local file=$1 at=$2 report=$3 status=0
    "$antt" "${args[@]}" "bootstrap/proof/src/$file.antt" >"$out/$report" 2>&1 || status=$?
    test "$status" = 1
    grep -F "TypeMismatch: in \`$at\`" "$out/$report"
}
sed -i 's/reply : Step pending/reply : Step start/;s/with_call pending 0 idle/with_call start 0 idle/' bootstrap/proof/src/Events.antt
refuse Events reply event.log
sed -i 's/segment 1 5 text/segment 1 7 text/' bootstrap/backend/src/Linker/Header.antt
refuse Link/Program has_parts segment.log
