#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# Modified to select the LLVM linker on macOS 15.
# link.sh IMAGE.s OUTPUT: on a Mac, makes the executable of what `--target aarch64-macos` wrote.
# No theorem covers this file.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
flags=$(sed -n 's|^// link:||p' "$1")
# On macOS 15 a signed image with explicit segment addresses can be
# killed on launch. Use relative segment placement there. Keep assembly
# controls without a guest image and the planted failure on the old path.
if [ -n "$flags" ] && [ -z "${PLANT:-}" ]; then
    linker=${RATTLE_LINKER:-auto}
    if [ "$linker" = auto ]; then
        case $(sw_vers -productVersion) in
            15.*) linker=lld ;;
            *) linker=apple ;;
        esac
    fi
    case $linker in
        lld) exec python3 -B "$here/../../../../../macos/macho.py" "$1" -o "$2" ;;
        apple) ;;
        *) echo "RATTLE_LINKER must be auto, lld or apple" >&2; exit 1 ;;
    esac
fi
# Without a choice clang takes this Mac's version, and an earlier macOS refuses the program.
case ${MACOSX_DEPLOYMENT_TARGET:-$(sw_vers -productVersion)} in
    1[0-9].*) ;;
    *) export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-26.0}" ;;
esac
# Keep the syscall return labels as symbols so a text offset past 8 MiB
# does not overflow a relocation addend. Apply -Wa,-L to the image alone.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
xcrun clang -arch arm64 -Wa,-L -c -x assembler "$1" -o "$tmp/image.o"
# PLANT=1 makes the shim lose the last byte of each write, for compare.sh.
# The new linker crashes as it writes the compact unwind table of this image.
xcrun clang -arch arm64 -O1 -Wall ${PLANT:+-DPLANT_WRITE} "$here/shim.c" "$here/gate.s" \
    "$tmp/image.o" $flags -Wl,-no_compact_unwind -o "$2"
codesign --verify --strict "$2"
