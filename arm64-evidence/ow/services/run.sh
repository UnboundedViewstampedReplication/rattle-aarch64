#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
uname -srmo
sha256sum ./check
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
timeout 30 ./check c > "$work/reference"
timeout 30 ./check rt > "$work/runtime"
cmp "$work/reference" "$work/runtime" || {
    diff -u "$work/reference" "$work/runtime" | head -40
    exit 1
}
sha256sum "$work/runtime" | cut -d' ' -f1
grep -E '^(case |PASS )' "$work/runtime"
