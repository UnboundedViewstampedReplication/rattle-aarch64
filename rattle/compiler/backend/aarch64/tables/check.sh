#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [PATH]: checks `specs/` and `lemmas/` of the AArch64 table runtime, mounted as `Rattle.tables`,
# and runs `tests/stubs/check.py`, which says that `specs/Stubs.antt` is the code of `src/stubs.rt`. Run it
# in the container, in the tree that `rattle-sync` has written, with AGENT=<name>. PATH is a file or folder of
# the project's `src/`, as `virtual/check.sh` takes it, and then the test doesn't run. BINARY is an
# executable that the compiler linked, for the test of the emitted code; without it, build/rattle if it is
# there. The mounts and the check are those of `virtual/check.sh`, whose variables apply.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../.." && pwd)
: "${AGENT:?set AGENT=<your name>, which names the scratch folder /home/dev/agents/<name>/tables}"
export CHECK_DIR=${CHECK_DIR:-/home/dev/agents/$AGENT/tables}
export ANTT=${ANTT:-/work/rattle/rattle/build/cargo/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-/home/dev/agents/proof-shared/cache}
if [ $# -gt 0 ]; then
  exec "$here/../virtual/check.sh" "tables:$1"
fi
status=0
"$here/../virtual/check.sh" tables || status=1
binary=${BINARY:-$root/build/rattle}
[ -x "$binary" ] || { binary=; echo "note: no compiled binary, so the emitted code isn't compared (set BINARY)" >&2; }
python3 -I "$here/tests/stubs/check.py" "$CHECK_DIR/mounts/tables" ${binary:+"$binary"} || status=1
exit $status
