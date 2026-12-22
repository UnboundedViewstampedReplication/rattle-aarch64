#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [chip] [ANTT-ARGS]: generates the two libraries with generate.py into CHECK_DIR/model and
# checks them. With `chip`, only the chip library is checked. Run it in the container, in the tree that
# `rattle-sync` has written. NO_CACHE=1 checks every declaration again. It exits with 1 if `antt check`
# fails or rejects any declaration.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=${ANTT:-/work/rattle/rattle/build/cargo/release/antt}
CHECK_DIR=${CHECK_DIR:-/home/dev/agents/${AGENT:-model}/a64-linux}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-/home/dev/agents/proof-shared/cache}
library=user
if [ "${1:-}" = chip ]; then library=chip; shift; fi
mkdir -p "$CHECK_DIR" "$ANTT_CACHE_DIR"
python3 "$here/generate.py" "$CHECK_DIR/model"
cd "$CHECK_DIR/model/$library"
status=0
"$antt" check . ${NO_CACHE:+--no-cache} "$@" > "$CHECK_DIR/check.log" 2>&1 || status=1
grep -E '^(\./)?\S+\.antt:[0-9]+:[0-9]+: [A-Z]' "$CHECK_DIR/check.log" | cut -c1-300 || true
grep -E 'library .X86(User)?.:' "$CHECK_DIR/check.log" | cut -c1-400 || true
if grep -qE '[1-9][0-9]* rejected' "$CHECK_DIR/check.log"; then status=1; fi
exit $status
