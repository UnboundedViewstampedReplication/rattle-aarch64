#!/bin/bash
# The theorems, then two false statements, each of which the checker must refuse. It changes
# specs/Table.antt while it runs and puts it back.
#   check.sh [BAZEL]     from anywhere in the checkout
set -euo pipefail
bazel=${1:-bazel}
cd "$(dirname "$0")"
table=specs/Table.antt
kept=$(mktemp) log=$(mktemp)
cp "$table" "$kept"
trap 'cp "$kept" "$table"' EXIT
run() {
  "$bazel" test --define=a64_logic=on //compiler/backend/aarch64/proofs/atomic_events:atomic_events_test > "$log" 2>&1
}
run || { tail -40 "$log"; exit 1; }
echo "accepted: the events of each operation"
refuse() { # WHAT THEOREM TRUE FALSE
  python3 - "$kept" "$table" "$2" "$3" "$4" <<'PY'
import sys
source, target, theorem, true, false = sys.argv[1:]
text = open(source).read()
start = text.index("pub " + theorem + " ")
at = text.index(true, start)
open(target, "w").write(text[:at] + false + text[at + len(true):])
PY
  if run; then echo "control $1: accepted"; exit 1; fi
  grep -q "^error.*" "$log" && grep -qF "${4##*.}" "$log" || { echo "control $1: refused for another reason"; tail -40 "$log"; exit 1; }
  echo "refused: $1"
}
refuse "a swap of any width said to be of 32 bits" quick_swap_events \
  "(L.width_of (width_of bytes))" "A.Bits32"
refuse "a releasing store said to acquire" store_event "Order.releases" "Order.acquires"
