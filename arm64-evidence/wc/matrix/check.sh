#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run in the disposable rattle/ view. Generated declarations use the normal cache.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
vectors=${1:-$here/../records/vectors.tsv}
vectors=$(realpath "$vectors")
antt=$(realpath "${ANTT:-/tools/antt}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/../../ow/theory/finite-process.sh" --prepare "$work/run"
"$antt" --version
sha256sum "$antt" "$vectors" "$here"/{proofs.py,check.sh,Readback.antt} \
    compiler/backend/aarch64/{assembler/specs/Encoding,model/a64/src/Step}.antt
cd "$work/run/bootstrap/proof"
cp "$here/Readback.antt" src/
echo 'pub mod Readback' > src/Lib.antt
for name in Encode Roundtrip Mutated; do
    python3 -IB "$here/proofs.py" "$vectors" "$name" > "src/$name.antt"
    echo "pub mod $name" >> src/Lib.antt
    sha256sum "src/$name.antt"
done
check() {
    "$antt" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 9GiB "src/$1.antt"
}
for module in Encode Roundtrip; do
    check "$module" 2>&1 | tee "$work/$module.log"
    grep -Fq "src/$module.antt: 250 declaration(s) admitted, 0 rejected, 0 with holes" "$work/$module.log"
done
if check Mutated > "$work/failure" 2>&1; then
    echo 'one-bit control unexpectedly accepted' >&2
    exit 1
fi
cat "$work/failure"
grep -q 'TypeMismatch: in .*check_movz001' "$work/failure"
grep -Fq '0 declaration(s) admitted, 1 rejected, 0 with holes' "$work/failure"
echo 'PASS one-bit encoding mutation rejected'
