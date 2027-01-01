#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run in a disposable rattle/ directory after ../view.sh and ../allowed.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
proof=bootstrap/proof/src
test -s "$proof/Allowed.antt"
cp "$here/WordBridge.antt" "$proof/"
grep -qx 'pub mod WordBridge' "$proof/Lib.antt" || echo 'pub mod WordBridge' >> "$proof/Lib.antt"
sha256sum "${ANTT:?path to antt}" "$proof/WordBridge.antt" "$proof/Allowed.antt"
"$ANTT" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB "$proof/WordBridge.antt"
