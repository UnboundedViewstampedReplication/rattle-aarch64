#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Invoke from a disposable checkout's rattle directory only.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mini=bootstrap/aarch64/mini
python3 -I "$here/model.py"
python3 -I "$mini/compose.py" . ../model
for d in backend proof mounts; do
    (cd "bootstrap/aarch64/$d" && find . -type f -name '*.antt' -exec cp --parents -t "../../$d/" {} +)
done
python3 -I "$mini/names.py"
python3 -I "$mini/flat.py"
MOUNTS_EXTRA=modules-a64 bash bootstrap/mounts/generate.sh
python3 -I "$mini/listing.py"
python3 -I "$mini/onelib.py"
