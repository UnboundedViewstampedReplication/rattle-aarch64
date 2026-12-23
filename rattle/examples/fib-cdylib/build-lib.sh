#!/usr/bin/env sh
# Build the Rattle C ABI Fibonacci library (libfib.so).
#
# This script runs on the AArch64 Linux Lima VM where the Rattle compiler
# toolchain lives. It compiles the `core` standard library crate and this
# crate with the bootstrap compiler, produces the C export image, and joins
# the Rattle code to that image as a shared object loadable with ctypes.
#
# Environment overrides:
#   RATTLE_ROOT  Rattle checkout root (must contain library/core and
#                build/stage1/bootstrap)
#   OUT_DIR      directory for generated artefacts (default: ./build)
#   CC           C compiler used to create the shared image (default: cc)

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
RATTLE_ROOT=${RATTLE_ROOT:-/home/consensussolutions.guest/rattle-aarch64/rattle}
OUT_DIR=${OUT_DIR:-"$SCRIPT_DIR/build"}
CC=${CC:-cc}
RATTLE="$RATTLE_ROOT/build/stage1/bootstrap"
CORE_SRC="$RATTLE_ROOT/library/core/src/lib.rt"
FIB_SRC="$SCRIPT_DIR/src/lib.rt"
LIBRARY_CRATES=core,os,access,heap,global,alloc,std

if [ ! -x "$RATTLE" ]; then
    echo "error: Rattle bootstrap compiler not found or not executable: $RATTLE" >&2
    exit 1
fi

if [ ! -f "$CORE_SRC" ]; then
    echo "error: core library source not found: $CORE_SRC" >&2
    exit 1
fi

if [ ! -f "$FIB_SRC" ]; then
    echo "error: Fibonacci library source not found: $FIB_SRC" >&2
    exit 1
fi

mkdir -p "$OUT_DIR"

echo "Building core library objects..."
if [ ! -f "$OUT_DIR/core.object" ]; then
    "$RATTLE" interface --library-crates "$LIBRARY_CRATES" \
        --crate-name core --output "$OUT_DIR/core.interface" "$CORE_SRC"
    "$RATTLE" codegen-interface --library-crates "$LIBRARY_CRATES" \
        --crate-name core --output "$OUT_DIR/core.codegen-interface" "$CORE_SRC"
    "$RATTLE" object --baseline --library-crates "$LIBRARY_CRATES" \
        --crate-name core --output "$OUT_DIR/core.object" "$CORE_SRC"
fi

echo "Building Fibonacci library objects..."
"$RATTLE" interface --library-crates "$LIBRARY_CRATES" \
    --crate-name fib --output "$OUT_DIR/fib.interface" \
    --interface "$OUT_DIR/core.interface" \
    --codegen-interface "$OUT_DIR/core.codegen-interface" "$FIB_SRC"
"$RATTLE" codegen-interface --library-crates "$LIBRARY_CRATES" \
    --crate-name fib --output "$OUT_DIR/fib.codegen-interface" \
    --interface "$OUT_DIR/core.interface" \
    --codegen-interface "$OUT_DIR/core.codegen-interface" "$FIB_SRC"
"$RATTLE" object --baseline --library-crates "$LIBRARY_CRATES" \
    --crate-name fib --output "$OUT_DIR/fib.object" \
    --interface "$OUT_DIR/core.interface" \
    --codegen-interface "$OUT_DIR/core.codegen-interface" "$FIB_SRC"

echo "Building C ABI export image..."
"$RATTLE" imports --library-crates "$LIBRARY_CRATES" \
    --crate-name fib --output "$OUT_DIR/fib.imports.o" \
    "$OUT_DIR/core.object" "$OUT_DIR/fib.object"
"$CC" -shared -Wl,-z,nodelete -o "$OUT_DIR/fib_image.so" \
    "$OUT_DIR/fib.imports.o" -lpthread

echo "Joining Rattle code to the shared image..."
"$RATTLE" link --unproved --library-crates "$LIBRARY_CRATES" \
    --crate-name fib --output "$OUT_DIR/libfib.so" \
    --image "$OUT_DIR/fib_image.so" \
    "$OUT_DIR/core.object" "$OUT_DIR/fib.object"

echo "Built $OUT_DIR/libfib.so"
