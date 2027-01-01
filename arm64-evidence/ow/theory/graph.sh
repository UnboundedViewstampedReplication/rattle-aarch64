#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Inside the private AArch64 view, after finite.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
for name in DAG Replay Linear; do
    sed 's/OrderedFragment\./RattleMiniProof.OW/g' \
        "$here/../ordering/fragment/src/$name.antt" > "$proof/OW$name.antt"
done
cp "$here/Graph.antt" "$proof/"
for name in OWDAG OWReplay OWLinear Graph; do
    grep -qx "pub mod $name" "$proof/Lib.antt" || echo "pub mod $name" >> "$proof/Lib.antt"
done
