#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [ANTT-ARGS]: checks the model with `antt check src`, in the container's copy of the tree
# (run `rattle-sync` on the Mac first). With NAME FILE, `check.sh nf FILE NAME` computes a value.
# It needs the mounts that bootstrap/mounts/generate.sh writes into rattle/build/mounts. The cache is
# per user, in ANTT_CACHE_DIR or under the home folder, so that two checks do not share one.

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=${ANTT:-/home/dev/boot/rattle/build/cargo/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$HOME/agents/${AGENT:-model}/cache}
mkdir -p "$ANTT_CACHE_DIR"
cd "$here"
if [ "${1:-}" = nf ]; then shift; exec "$antt" nf --whole "$@"; fi
exec "$antt" check src "$@"
