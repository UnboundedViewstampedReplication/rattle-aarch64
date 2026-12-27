#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Kit preparation only. End users receive one self-contained native driver
# alongside the installed compiler and library objects.
set -eu
[ "$#" = 1 ] || { echo "usage: sh build.sh PREFIX" >&2; exit 2; }
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
runtime=${RATTLE_RUNTIME:-"$src/../../rattle/compiler/backend/aarch64/macos"}
prefix=$(CDPATH= cd -- "$1" && pwd -P)
test -x "$prefix/bin/rattle-bootstrap"
test -f "$prefix/lib/std.object"
target=$prefix/bin/rattle-native
if [ -e "$target" ] || [ -L "$target" ]; then
    echo "choose a prefix without bin/rattle-native" >&2
    exit 1
fi
tmp=$(mktemp -d "$prefix/bin/.native.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
export MACOSX_DEPLOYMENT_TARGET=26.0
# All native fixups precede the guest. Keep ordinary dyld opcodes and space
# for a new LC_CODE_SIGNATURE. The runtime itself is a build input only.
xcrun clang -arch arm64 -O1 -Wl,-no_adhoc_codesign,-no_fixup_chains,-headerpad,0x200,-x \
    -Wl,-segprot,__RRO,r,r,-segprot,__RTEXT,rx,rx,-segprot,__RDATA,rw,rw \
    "$runtime/shim.c" "$runtime/gate.s" "$src/runtime.s" -o "$tmp/runtime"
xcrun clang -arch arm64 -O2 -Wall -Wextra -Werror \
    -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __rtemplate -Xlinker "$tmp/runtime" \
    "$src/main.c" -o "$tmp/rattle-native"
/usr/bin/codesign --verify --strict "$tmp/rattle-native"
ln "$tmp/rattle-native" "$target"
