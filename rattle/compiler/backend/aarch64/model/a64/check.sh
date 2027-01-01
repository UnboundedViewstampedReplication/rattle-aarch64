#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [ANTT-ARGS]: checks the model with `antt check src`, from any checkout on ARM64 Linux, with
# ANTT or the checker built in antt/ (cargo build --release -p antt). With NAME FILE, `check.sh nf FILE NAME` computes a value.
# It needs build/mounts-proofs (MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs
# bootstrap/mounts/generate.sh). The cache is
# per user, in ANTT_CACHE_DIR or under the home folder, so that two checks do not share one.

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=${ANTT:-$here/../../../../../../antt/target/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$here/../../../../../build/antt-cache}
mkdir -p "$ANTT_CACHE_DIR"
cd "$here"
if [ "${1:-}" = nf ]; then shift; exec "$antt" nf --whole "$@"; fi
exec "$antt" check src "$@"
