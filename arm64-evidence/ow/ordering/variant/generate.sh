#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
export CHECKS=$(cd "$(dirname "$0")" && pwd)
export SOURCE=$(cd "$CHECKS/../../../../rattle/compiler/backend/aarch64" && pwd)
orig="$SOURCE/runtime/tests/native/run.sh"
export WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir "$1"
destination=$(realpath "$1")
sed '/^stage=/,$d' "$orig" >"$WORK/generator"
sed -i '/^library=/i python3 "$CHECKS/modify.py" "$work/harness" "$SOURCE"' "$WORK/generator"
echo 'source "$CHECKS/more.sh"' >> "$WORK/generator"
bash -c 'source "$WORK/generator"' "$orig"
cp -R "$WORK/harness/out/linux" "$WORK/harness/out/libc" "$destination/"
cp "$WORK/words" "$destination/"
python3 "$CHECKS/check.py" "$destination"
ALL_S="$destination/linux/all.s" bash "$CHECKS/../compile.sh" "$destination/cases"
(cd "$destination/cases" && sh run.sh)
