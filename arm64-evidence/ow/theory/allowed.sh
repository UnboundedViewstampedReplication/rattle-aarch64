#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Mount the original store-buffer theory without an extra Bazel build.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
for name in Apart Suffices Order Scheduled Linear Ordered; do
    sed 's/Rattle\.apart\.specs\./RattleMiniProof.ARM/g' \
        "compiler/backend/aarch64/proofs/apart/specs/$name.antt" > "$proof/ARM$name.antt"
    grep -qx "pub mod ARM$name" "$proof/Lib.antt" || echo "pub mod ARM$name" >> "$proof/Lib.antt"
done
cp "$here/Allowed.antt" "$proof/"
grep -qx 'pub mod Allowed' "$proof/Lib.antt" || echo 'pub mod Allowed' >> "$proof/Lib.antt"
# The private helpers first/rest of Derived are needed for induction on walk.
# Add declarations after its source, changing only the common import prefix.
{
    grep "^from " "$here/Written.inc"
    sed 's/Rattle\.apart\.specs\./RattleMiniProof.ARM/g' \
        compiler/backend/aarch64/proofs/apart/specs/Derived.antt
    grep -v "^from " "$here/Written.inc"
} > "$proof/ARMDerived.antt"
grep -qx 'pub mod ARMDerived' "$proof/Lib.antt" || echo 'pub mod ARMDerived' >> "$proof/Lib.antt"
