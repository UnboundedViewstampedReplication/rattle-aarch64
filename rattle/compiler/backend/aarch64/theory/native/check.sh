#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [ANTT-ARGS]: checks the native running library with `antt check src`, or one file if an argument names it, in the container's copy of the
# tree (`rattle-sync` first). `check.sh nf FILE NAME` computes a value. The cache is per user, in
# ANTT_CACHE_DIR or under the home folder.

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=${ANTT:-/home/dev/boot/rattle/build/cargo/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$HOME/agents/${AGENT:-native}/cache}
mkdir -p "$ANTT_CACHE_DIR"
cd "$here"
if [ "${1:-}" = nf ]; then shift; exec "$antt" nf --whole "$@"; fi
# `check.sh --allow-holes src/FILE.antt` checks one file, and `check.sh` the whole library.
for a in "$@"; do
  case $a in *.antt) exec "$antt" check "$@" ;; esac
done
exec "$antt" check src "$@"
