#!/usr/bin/env sh
# Build and run the Fibonacci Rattle example.
# This script is POSIX compliant and passes shellcheck.

set -eu

# Configuration
RATTLE_ROOT="/home/consensussolutions.guest/rattle-arm64"
FIB_DIR="$HOME/rattle-arm64/examples/fib"
ANTT_BIN="$RATTLE_ROOT/antt/target/release/antt"
STAGE0_SH="$RATTLE_ROOT/rattle/reference/stage0/stage0.sh"
CRATES_FILE="$FIB_DIR/fib.crates"
OUTPUT_ELF="$FIB_DIR/fib.elf"

export RATTLE_BACKEND=aarch64
export ANTT="$ANTT_BIN"

echo "--- Starting Fibonacci Build ---"

# 1. Ensure crates file exists
if [ ! -f "$CRATES_FILE" ]; then
    echo "Creating crates file..."
    cat <<EOF > "$CRATES_FILE"
core $RATTLE_ROOT/rattle/library/core/src/lib.rt
os $RATTLE_ROOT/rattle/library/os/src/lib.rt core
access $RATTLE_ROOT/rattle/library/access/src/lib.rt core os
global $RATTLE_ROOT/rattle/library/global/src/lib.rt core
alloc $RATTLE_ROOT/rattle/library/alloc/src/lib.rt core global
heap $RATTLE_ROOT/rattle/library/heap/src/lib.rt core access os
std $RATTLE_ROOT/rattle/library/std/src/lib.rt core access alloc global heap os
fib $FIB_DIR/src/main.rt std
EOF
fi

# 2. Build the binary
echo "Compiling Rattle source to ELF..."
time "$STAGE0_SH" --unproved "$CRATES_FILE" "$OUTPUT_ELF"

# 3. Run the binary
echo "Running Fibonacci with n=10..."
time "$OUTPUT_ELF" 10

echo "--- Build and Execution Complete ---"
