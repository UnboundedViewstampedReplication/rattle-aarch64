#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run in AArch64 Linux with gcc, GNU as and the Rattle compiler.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
harness="$repo/rattle/compiler/backend/aarch64/runtime/tests/native"
mkdir -p "$1"
out=$(cd "$1" && pwd)
if [ -z "${ALL_S:-}" ]; then
    # run.sh uses $0 for its own path, so invoke the generation part with
    # that path as argv[0]. The full suite also runs unrelated programs.
    workdir=$(mktemp -d)
    trap 'rm -rf "$workdir"' EXIT
    # The native harness normally reserves 256 MiB of static tables.
    # This test uses no tables. Give the harness 1 MiB so the entire
    # program can run under RLIMIT_AS=64 MiB. Keep runtime code untouched.
    sed '/^stage=/,$d' "$harness/run.sh" > "$workdir/driver"
    sed -i '/^library=/i sed -i "s/256 << 20/1 << 20/" "$work/harness/limits/src/lib.rt"' "$workdir/driver"
    WORK="$workdir" bash -c 'source "$WORK/driver"' "$harness/run.sh"
    grep -q 'DEFAULT_TABLE_SPACE_BYTES: u64 = 1 << 20;' "$workdir/harness/limits/src/lib.rt"
    ALL_S="$workdir/harness/out/linux/all.s"
fi
sha256sum "$ALL_S"
gcc -Wall -Wextra -Werror -O2 -march=armv8.1-a -mno-outline-atomics -nostdlib -static \
    -ffreestanding -fno-stack-protector -Wl,-e,rt_start -Wl,-z,max-page-size=65536 \
    "$here/threads.c" "$harness/c/tramp.s" "$harness/c/defs_b.s" "$ALL_S" -o "$out/threads"
cp "$here/run.sh" "$out/"
sha256sum "$out/threads"
