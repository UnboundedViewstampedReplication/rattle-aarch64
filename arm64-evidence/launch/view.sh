#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# view.sh OUT: a private copy of the process model, generated from this checkout, and the project
# ArmLaunch beside it. It builds nothing with Bazel and takes no proof from a cache.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
mkdir "$1"
out=$(cd "$1" && pwd)
export LC_ALL=C
tar -C "$root" -cf - antt/{lib,port,third_party} x86-model rattle/antt rattle/bazel rattle/bootstrap/{steps.sh,mounts} \
    rattle/compiler/backend/refinement/model rattle/compiler/backend/aarch64/model | tar -C "$out" -xf -
cd "$out/rattle"
# The first step of bootstrap/mounts/generate.sh. The rest of it mounts the compiler, which nothing here uses.
source bootstrap/steps.sh
step=$(sed -n '/^write_model() {$/,/^}$/p' bootstrap/mounts/generate.sh)
[ "$step" ]
eval "$step"
mkdir build
write_model build/x86-model
python3 -I compiler/backend/aarch64/model/a64-linux/generate.py "$out/model"
# No module that a launch needs is about A64, and that library's own mounts take a build.
python3 -I - "$out"/model/{chip,user}/antt-project.json <<'EOF'
import json, sys
for path in sys.argv[1:]:
    project = json.load(open(path))
    project["mounts"].pop("A64", None)
    json.dump(project, open(path, "w"), indent=2)
EOF
mkdir -p "$out/launch/src"
cp "$here"/theory/*.antt "$out/launch/src/"
printf 'pub mod %s\n' Observed Launch Computed Check >"$out/launch/src/Lib.antt"
cat >"$out/launch/antt-project.json" <<'EOF'
{
  "name": "ArmLaunch",
  "mounts": {
    "X86": "../model/chip",
    "X86User": "../model/user",
    "native": "../rattle/antt/lib/native",
    "std": "../rattle/antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
EOF
