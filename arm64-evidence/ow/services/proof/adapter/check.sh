#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Keep the call table and all checker products outside the working copy.
set -euo pipefail
root=$(cd "$(dirname "$0")/../../../../.." && pwd)
checker=$(realpath "$(command -v "${ANTT:-antt}")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir -p rattle arm64-evidence/ow/services
ln -s "$root/antt" antt
ln -s "$root/x86-model" x86-model
ln -s "$root/rattle/bazel" rattle/bazel
ln -s "$root/rattle/third_party" rattle/third_party
cp -R "$root/rattle/antt" "$root/rattle/logic" rattle/
cp -R "$root/arm64-evidence/ow/services/proof" arm64-evidence/ow/services/
(
  cd rattle
  source "$root/rattle/bootstrap/steps.sh"
  write_call_table build/call-table/src
)
# Generate the same AArch64 argument model used by the production observer.
backend=rattle/compiler/backend/aarch64
mkdir -p "$backend/model" rattle/build/{x86-model,observer/src}
cp -R "$root/$backend/model/a64-linux" "$backend/model/"
(
  cd rattle
  source "$root/rattle/bootstrap/steps.sh"
  while read -r sum file; do
    to=build/x86-model/${file%%/*}/${file#*/*/*/}
    mkdir -p "${to%/*}"
    model_header "$file" >> build/x86-model/HEADERS
    model_body "$file" > "$to"
    echo "$sum  $to"
  done < "$root/rattle/compiler/backend/refinement/model/source/model.lock" |
    sha256sum --check --strict --quiet
)
python3 -B "$backend/model/a64-linux/generate.py" rattle/build/a64-model
# Neither Interface.Arg nor ReadBack imports CPU execution. Drop the unused
# A64 mount from the generated projects. Importing it would then fail closed.
python3 -B - <<'PYTHON'
import json
from pathlib import Path
for library in ("chip", "user"):
    path = Path("rattle/build/a64-model") / library / "antt-project.json"
    project = json.loads(path.read_text())
    del project["mounts"]["A64"]
    path.write_text(json.dumps(project))
PYTHON
cp "$root/$backend/proofs/refinement/linux/specs/ReadBack.antt" rattle/build/observer/src/
echo 'pub mod ReadBack' > rattle/build/observer/src/Lib.antt
cat > rattle/build/observer/antt-project.json <<'JSON'
{
  "name": "Observer",
  "mounts": {
    "X86": "../a64-model/chip",
    "X86User": "../a64-model/user",
    "native": "../../antt/lib/native",
    "std": "../../antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
JSON
cd arm64-evidence/ow/services/proof/adapter
"$checker" --version
"$checker" check --no-cache -j 4 src
