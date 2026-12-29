#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run from the AArch64 rattle/ view, with ANTT set: checks Family.antt, then that three false versions of it
# are refused. It writes its copies into the view's proofs of the virtual chip, so the view is one to throw away.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
project=compiler/backend/aarch64/virtual/theory
# The library's own check.sh makes the mount of the virtual crate that its proofs need.
checker() { ANTT=${ANTT:?set ANTT} bash check.sh "src/$1.antt" 2>&1; }

# The copy and each false version: its name, what it changes and into what. A module is checked only if
# the library names it.
python3 -B - "$here/Family.antt" "$project/src" <<'PY'
import sys
text = open(sys.argv[1], encoding="utf-8").read()
open(f"{sys.argv[2]}/AluFamily.antt", "w", encoding="utf-8").write(text)
modules = ["AluFamily"]
for name, old, new in [
    ("AluOtherOperation", "lowers_alu op left source\n", "lowers_alu V.AluOp.Add left source\n"),
    ("AluOtherWord", "alu_runs op d n m", "alu_runs A.AluOp.Add d n m"),
    ("AluNoAssumption", "next room can =\n    alu_runs op d n m to st core wf shows next room can",
     "next room can =\n    alu_runs op d n m to st core wf shows next room tt"),
]:
    if text.count(old) != 1:
        raise SystemExit(f"Family.antt has changed: {old!r}")
    open(f"{sys.argv[2]}/{name}.antt", "w", encoding="utf-8").write(text.replace(old, new))
    modules.append(name)
with open(f"{sys.argv[2]}/Lib.antt", "a", encoding="utf-8") as library:
    library.write("".join(f"pub mod {name}\n" for name in modules))
PY

"$ANTT" --version
# The mount of the crates' specs that the proofs about the virtual chip need.
[ -d build/mounts-proofs ] || MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs bash bootstrap/mounts/generate.sh
cd "$project"
if ! out=$(checker AluFamily); then echo "$out"; exit 1; fi
echo "$out" | tail -n 1 | cut -c1-200
echo "$out" | grep -q ' 0 rejected, 0 with holes' || exit 1
for name in AluOtherOperation AluOtherWord AluNoAssumption; do
  if out=$(checker "$name"); then echo "FAIL: $name was accepted"; exit 1; fi
  echo "$out" | grep -q ' 1 rejected' || { echo "$out"; echo "FAIL: $name failed for another reason"; exit 1; }
  echo "refused: $name"
done
echo "PASS"
