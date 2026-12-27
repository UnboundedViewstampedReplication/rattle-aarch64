#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# link.sh OUTPUT: links answer.s on any system with clang and LLD 18.1.3, whose version is in the file. OUTPUT has to be
# named answer, since the signature has the name too. libSystem.tbd stands for the library, of which nothing is used.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"${CLANG:-clang-18}" -target arm64-apple-macos15.0 -c "$here/answer.s" -o "$work/answer.o"
"${LLD:-ld64.lld-18}" -arch arm64 -platform_version macos 15.0 15.0 -adhoc_codesign -o "$1" \
    "$work/answer.o" "$here/libSystem.tbd"
