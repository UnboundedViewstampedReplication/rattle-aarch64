#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# add-target.sh [--dry-run]
#
# Lists "aarch64-linux" next to "x86_64-linux" in every `#![targets("x86_64-linux")]` of the tree, so that
# each crate that has the line can be built for either target. A crate with no line supports the target that
# it is built for. Running it again changes nothing.
#
#   --dry-run  only name the files that would change
#
# An attribute that lists no target, as in tests/language/errors/target.rt, is left alone, and so is one in
# a string. Files are written in place, since the container's view of the shared folder can keep an old
# version of a file that is replaced.
set -euo pipefail

dry=
for word in "$@"; do
  case $word in
    --dry-run) dry=yes ;;
    *) echo "usage: add-target.sh [--dry-run]" >&2; exit 2 ;;
  esac
done

# This file is in compiler/backend/aarch64 of the folder that has compiler/, library/ and tests/.
root=$(cd "$(dirname "$0")/../../.." && pwd)
[ -d "$root/compiler" ] || { echo "error: no $root/compiler; is this script in the compiler's tree?" >&2; exit 1; }

list=$(mktemp "${TMPDIR:-/tmp}/add-target.XXXXXX")
copy=$(mktemp "${TMPDIR:-/tmp}/add-target.XXXXXX")
trap 'rm -f "$list" "$copy"' EXIT

# The attribute is alone on its line. The bootstrap's own build folder holds copies, which it makes again.
find "$root" -path "$root/build" -prune -o -name '*.rt' -type f -print0 |
  xargs -0 grep -lE '^#!\[targets\("x86_64-linux"\)\]' | sort > "$list" || true

count=0
while IFS= read -r file; do
  count=$((count + 1))
  if [ -n "$dry" ]; then
    echo "$file"
    continue
  fi
  sed -E 's/^#!\[targets\("x86_64-linux"\)\]/#![targets("x86_64-linux", "aarch64-linux")]/' "$file" > "$copy"
  cat "$copy" > "$file"
done < "$list"
echo "targets: $count file(s) ${dry:+would be }changed"
