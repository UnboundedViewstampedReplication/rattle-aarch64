#!/usr/bin/env sh
# Build and run the C ABI (FFI) smoke test.
#
# FIXME: not working as at 938ab24ab: the stage-0 compiler rejects
# `unsafe extern "C"` blocks ("a foreign block"), so this script cannot build
# the example until a bootstrapped compiler is available.
#
# The helpers in helpers.c must be compiled and linked with the Rattle program
# (see BUILD.bazel); this script only drives the stage-0 compiler.

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
STAGE0_SH="$REPO_ROOT/rattle/reference/stage0/stage0.sh"
ANTT_BIN=${ANTT:-"$REPO_ROOT/antt/target/release/antt"}
CRATES_FILE="$SCRIPT_DIR/ffi.crates"
OUTPUT_ELF="$SCRIPT_DIR/ffi.elf"

export RATTLE_BACKEND=aarch64
export ANTT="$ANTT_BIN"

echo "--- Building FFI smoke test (FIXME: not working as at 938ab24ab) ---"

cat <<EOF > "$CRATES_FILE"
core $REPO_ROOT/rattle/library/core/src/lib.rt
os $REPO_ROOT/rattle/library/os/src/lib.rt core
access $REPO_ROOT/rattle/library/access/src/lib.rt core os
global $REPO_ROOT/rattle/library/global/src/lib.rt core
alloc $REPO_ROOT/rattle/library/alloc/src/lib.rt core global
heap $REPO_ROOT/rattle/library/heap/src/lib.rt core access os
std $REPO_ROOT/rattle/library/std/src/lib.rt core access alloc global heap os
ffi-smoke $SCRIPT_DIR/main.rt std
EOF

time "$STAGE0_SH" --unproved "$CRATES_FILE" "$OUTPUT_ELF"
time "$OUTPUT_ELF"
