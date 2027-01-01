#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run only in the private AArch64 view prepared by check.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
for name in History Order; do
    sed 's/OrderedFragment\.History/RattleMiniProof.OWHistory/g' \
        "$here/../ordering/fragment/src/$name.antt" > "$proof/OW$name.antt"
done
cp "$here/Finite.antt" "$proof/"
for name in OWHistory OWOrder Finite; do
    grep -qx "pub mod $name" "$proof/Lib.antt" || echo "pub mod $name" >> "$proof/Lib.antt"
done
