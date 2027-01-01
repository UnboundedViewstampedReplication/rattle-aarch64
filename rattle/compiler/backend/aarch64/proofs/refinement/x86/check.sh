#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [ANTT-ARGS]: generates the AArch64 `Rattle.x86_processor` with generate.py into CHECK_DIR/twin,
# over the model of `model/a64-linux`, and checks it. It needs `build/mounts-proofs`. NO_CACHE=1 checks
# every declaration again. It exits with 1 if `antt check` fails or rejects any declaration.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=${ANTT:-$here/../../../../../../../antt/target/release/antt}
CHECK_DIR=${CHECK_DIR:-$here/../../../../../../build/check/x86-processor}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$here/../../../../../../build/antt-cache}
mkdir -p "$CHECK_DIR" "$ANTT_CACHE_DIR"
python3 -B "$here/../../../model/a64-linux/generate.py" "$CHECK_DIR/twin"
python3 -B "$here/generate.py" "$CHECK_DIR/twin"
cd "$CHECK_DIR/twin/x86_processor"
status=0
"$antt" check src ${NO_CACHE:+--no-cache} "$@" > "$CHECK_DIR/check.log" 2>&1 || status=1
grep -E '^(\./)?\S+\.antt:[0-9]+:[0-9]+: [A-Z]' "$CHECK_DIR/check.log" | cut -c1-300 || true
grep -E '^antt-project.json: library' "$CHECK_DIR/check.log" | cut -c1-400 || true
if grep -qE '[1-9][0-9]* rejected' "$CHECK_DIR/check.log"; then status=1; fi
exit $status
