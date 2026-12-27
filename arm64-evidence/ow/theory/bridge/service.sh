#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run in a disposable rattle/ directory after ../view.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
test -s "$proof/CatInstance.antt"
cp "$here/../../ordering/atomic/src/Lib.antt" "$proof/OWAtoms.antt"
for name in Lower Regions; do
    sed -e 's/OrderedFragment\./RattleMiniProof.OW/g' -e 's/from OrderedAtoms use/from RattleMiniProof.OWAtoms use/' \
        "$here/../../ordering/fragment/src/$name.antt" > "$proof/OW$name.antt"
done
cp "$here"/Service.antt "$proof/"
for name in OWAtoms OWLower OWRegions Service; do
    grep -qx "pub mod $name" "$proof/Lib.antt" || echo "pub mod $name" >> "$proof/Lib.antt"
done
python3 -I bootstrap/aarch64/mini/onelib.py >/dev/null
sha256sum "${ANTT:?path to antt}" "$proof"/{Service,OWRegions}.antt \
    compiler/backend/aarch64/proofs/refinement/threads/src/{Machine,Kernel,Buffers}.antt
"$ANTT" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB "$proof/Service.antt"
