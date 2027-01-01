#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Inside the private AArch64 view, after finite.sh and graph.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
cp "$here/../ordering/atomic/src/Lib.antt" "$proof/OWAtoms.antt"
for name in Lower Regions Schedule Bridge Project Typed; do
    sed -e 's/OrderedFragment\./RattleMiniProof.OW/g' -e 's/from OrderedAtoms use/from RattleMiniProof.OWAtoms use/' \
        "$here/../ordering/fragment/src/$name.antt" > "$proof/OW$name.antt"
done
cp "$here"/{Pins,Samples}.antt "$proof/"
for name in OWAtoms OWLower OWRegions OWSchedule OWBridge OWProject OWTyped Pins Samples; do
    grep -qx "pub mod $name" "$proof/Lib.antt" || echo "pub mod $name" >> "$proof/Lib.antt"
done
