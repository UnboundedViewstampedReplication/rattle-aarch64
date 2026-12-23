#!/usr/bin/env sh
# Build and run the Fibonacci Rattle example on AArch64 Linux.
#
# Usage: ./build-fib.sh [n]
#   n  the Fibonacci index to compute (default: 10)
#
# The example is compiled with the stage-0 compiler (reference/stage0) to an
# AArch64 ELF executable and then run natively. Both steps are timed.
#
# Environment overrides:
#   ANTT  path to the release antt binary (default: <repo>/antt/target/release/antt)

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
STAGE0_SH="$REPO_ROOT/rattle/reference/stage0/stage0.sh"
ANTT_BIN=${ANTT:-"$REPO_ROOT/antt/target/release/antt"}
CRATES_FILE="$SCRIPT_DIR/fib.crates"
OUTPUT_ELF="$SCRIPT_DIR/fib.elf"
N=${1:-10}

export RATTLE_BACKEND=aarch64
export ANTT="$ANTT_BIN"

if [ ! -x "$ANTT_BIN" ]; then
    echo "error: antt binary not found or not executable: $ANTT_BIN" >&2
    exit 1
fi

if [ ! -f "$STAGE0_SH" ]; then
    echo "error: stage-0 compiler script not found: $STAGE0_SH" >&2
    exit 1
fi

echo "--- Building Fibonacci example (n=$N) ---"

# The stage-0 runner reads a crate manifest: each line names a crate, its root
# source file and its dependencies.
cat <<EOF > "$CRATES_FILE"
core $REPO_ROOT/rattle/library/core/src/lib.rt
os $REPO_ROOT/rattle/library/os/src/lib.rt core
access $REPO_ROOT/rattle/library/access/src/lib.rt core os
global $REPO_ROOT/rattle/library/global/src/lib.rt core
alloc $REPO_ROOT/rattle/library/alloc/src/lib.rt core global
heap $REPO_ROOT/rattle/library/heap/src/lib.rt core access os
std $REPO_ROOT/rattle/library/std/src/lib.rt core access alloc global heap os
fib $SCRIPT_DIR/main.rt std
EOF

echo "Compiling Rattle source to AArch64 ELF..."
time "$STAGE0_SH" --unproved "$CRATES_FILE" "$OUTPUT_ELF"

echo "Running Fibonacci with n=$N..."
time "$OUTPUT_ELF" "$N"

echo "--- Build and Execution Complete ---"
