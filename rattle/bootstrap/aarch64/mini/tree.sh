#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# tree.sh [DEST]: says at once if the checkout around this folder lacks one of antt/, rattle/ and x86-model/; with DEST,
# copies the three there as they stand, without Bazel's links into its output and without what was built there.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../.." && pwd)
for need in antt/lib/native rattle/MODULE.bazel x86-model/x86-user; do
  [ -e "$root/$need" ] || { echo "error: $root/$need is missing: run this in a checkout of the whole repository" >&2; exit 2; }
done
# check.sh compiles cat with the compiler of this checkout, so it has to be there before anything runs.
[ -x "$root/rattle/build/rattle" ] || { echo "error: $root/rattle/build/rattle is missing: build the compiler first (rattle/README.md, Building from source)" >&2; exit 2; }
[ $# = 0 ] && exit 0
mkdir -p "$1"
(cd "$root" && tar cf - --exclude='bazel-*' --exclude='antt/target' --exclude='rattle/build' antt rattle x86-model) | tar xf - -C "$1"
