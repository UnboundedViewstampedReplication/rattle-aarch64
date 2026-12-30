#!/bin/sh
# What replay.py reads, taken from Bazel on arm64 Linux. Run it in rattle/ of a checkout; it writes NEW_FOLDER.tar,
# to be unpacked on the Mac. The first command is a full proof run (about 73 minutes): the generated files have to
# exist before they can be copied.
# Usage: export.sh NEW_FOLDER
set -eu
here=$(cd "$(dirname "$0")" && pwd)
[ $# -eq 1 ] && [ ! -e "$1" ] && [ ! -e "$1.tar" ] || { echo "usage: export.sh NEW_FOLDER"; exit 2; }
mkdir "$1"
out=$(cd "$1" && pwd)
D='--define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on'
bazel test $D //compiler:proved
bazel build $D //compiler/cli/source-hash:source //compiler/backend/aarch64/tables/listings:table_listings_source
tests=$(bazel query 'tests(//compiler:proved)' | tr '\n' ' ')
# Some of the suite's targets are x86-64 only, so aquery ends with an error after it has written its answer.
bazel aquery $D --keep_going --output=jsonproto \
    "mnemonic(\"Rattle(Logic|Interface|Contracts|Theorem|Typing)\", deps(set($tests)))" > "$out/aquery.json" || true
python3 -B "$here/export.py" "$out/aquery.json" //compiler/cli/rattle:rattle.crate > "$out/generated.txt"
bin=$(bazel info $D bazel-bin)
root=$(bazel info $D execution_root)
mkdir "$out/gen" "$out/ct" "$out/src"
tar -C "$bin" -chf - -T "$out/generated.txt" | tar -C "$out/gen" -xf -
tar -C "$root" -chf - external/+call_table+call_table external/+x86_model+x86_model | tar -C "$out/ct" -xf -
chmod -R u+w "$out/gen" "$out/ct"
git -C .. archive HEAD rattle antt | tar -C "$out/src" -xf -
git -C .. rev-parse --short=9 HEAD > "$out/COMMIT"
tar -C "$out" -cf "$out.tar" .
echo "$out.tar"
