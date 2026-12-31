#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Start with a trusted, freshly generated hello_rattle. Change only a throwaway copy.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: $0 PATH_TO_HELLO_RATTLE" >&2; exit 2; }
seed=$(cd "$1" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -R "$seed" "$work/control"
(
    cd "$seed"
    [[ $(rattle-mac test --list) == '33c66eece1f91a72 hello_rattle::test_checked_add' ]]
    rattle-mac test
)
diff -qr "$seed" "$work/control"
cd "$work/control"
python3 -IB - <<'PY'
from pathlib import Path

path = Path("src/main.rt")
seed = path.read_bytes()
control = seed.replace(b"checked_add(i64::MAX, 1), None", b"checked_add(i64::MAX, 1), Some(0)")
if seed == control:
    raise SystemExit("Missing overflow assertion")
path.write_bytes(control)
PY
status=0
rattle-mac test --filter 33c66eece1f91a72 > "$work/log" || status=$?
cat "$work/log"
[[ $status == 1 ]]
grep -Fxq 'FAILED  hello_rattle::test_checked_add: panicked' "$work/log"
echo 'PASS: the original starter passed unchanged and the wrong expectation failed.'
