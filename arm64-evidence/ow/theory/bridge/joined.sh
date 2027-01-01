#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Invoke from a disposable rattle/ directory after ../view.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
test -s "$proof/CatInstance.antt"
bash "$here/../allowed.sh"
cp "$here/../../ordering/atomic/src/Lib.antt" "$proof/OWAtoms.antt"
for name in Lower Regions; do
    sed -e 's/OrderedFragment\./RattleMiniProof.OW/g' -e 's/from OrderedAtoms use/from RattleMiniProof.OWAtoms use/' \
        "$here/../../ordering/fragment/src/$name.antt" > "$proof/OW$name.antt"
done
cp "$here"/{Service,WordBridge,Emitted,Joined}.antt "$proof/"
for name in OWAtoms OWLower OWRegions Service WordBridge Emitted Joined; do
    grep -qx "pub mod $name" "$proof/Lib.antt" || echo "pub mod $name" >> "$proof/Lib.antt"
done
python3 -I bootstrap/aarch64/mini/onelib.py >/dev/null
sha256sum "${ANTT:?path to antt}" "$proof"/{Joined,WordBridge,Service,Emitted,OWRegions,Allowed,ARMSuffices}.antt
"$ANTT" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB "$proof/Joined.antt"
