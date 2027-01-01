#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Tries a release of pack-release.sh as someone who just downloaded it would, in an empty folder and an empty
# environment: checks every file against MANIFEST, and that a changed, a missing and an added file are noticed, and
# builds and runs hello world and cat, which has contracts. With the release's rattle/build/proved it gives both a
# verdict, so their contracts are proved of their MIR, and checks that a cat which breaks its contract gets none.
# Without it they are built with no proofs, and the last line says so.
#
#   test-release.sh ARCHIVE [SHA256]
#
# SHA256 is the archive's published hash; MANIFEST alone can't show that the archive is the published one.

set -euo pipefail
shopt -s inherit_errexit
export LC_ALL=C

[ $# -ge 1 ] || { echo "usage: test-release.sh ARCHIVE [SHA256]" >&2; exit 2; }

if [ -z "${RELEASE_TEST_DIR-}" ]; then
  dir=$(mktemp -d)
  trap 'chmod -R u+w "$dir"; rm -rf "$dir"' EXIT
  mkdir "$dir/home" "$dir/release" "$dir/programs"
  env -i PATH=/usr/bin:/bin HOME="$dir/home" LC_ALL=C RELEASE_TEST_DIR="$dir" \
    bash "$(realpath "$0")" "$(realpath "$1")" "${@:2}"
  exit
fi

fail() {
  echo "test-release.sh: FAILED: $1" >&2
  exit 1
}

archive=$1 dir=$RELEASE_TEST_DIR
[ $# -lt 2 ] || [ "$(sha256sum < "$archive" | cut -d' ' -f1)" = "$2" ] || fail "the archive's hash isn't $2"
tar -xzf "$archive" --no-same-owner -C "$dir/release"
root=$(echo "$dir"/release/*)
[ -f "$root/MANIFEST" ] || fail "no MANIFEST"

# verify: the files and links are exactly MANIFEST's, with its hashes.
verify() (
  cd "$root"
  sed '1,/^$/d' MANIFEST | grep -v '^link ' > "$dir/sums"
  sha256sum --check --strict --quiet "$dir/sums" > /dev/null 2>&1 || return 1
  diff <(sed '1,/^$/d' MANIFEST) <(
    find . -type f ! -path ./MANIFEST -print0 | sort -z | xargs -0 sha256sum
    find . -type l -printf 'link %p -> %l\n' | sort
  ) > /dev/null
)

verify || fail "the files aren't MANIFEST's"
grep -E '^(commit|compiler|compiler-built-by|proof-results|verdicts|notices) ' "$root/MANIFEST"

# A changed byte, a missing file and an added one have to be noticed.
victim=$root/rattle/build/built/std.rto
cp "$victim" "$dir/kept"
printf '\1' | dd of="$victim" bs=1 seek=100 conv=notrunc status=none
cmp -s "$victim" "$dir/kept" && printf '\2' | dd of="$victim" bs=1 seek=100 conv=notrunc status=none
! verify || fail "a changed file passed"
rm "$victim"
! verify || fail "a missing file passed"
cp "$dir/kept" "$victim"
touch "$root/added"
! verify || fail "an added file passed"
rm "$root/added"
verify || fail "the restored files don't pass"
echo "MANIFEST holds, and notices a changed, a missing and an added file"

cat > "$dir/programs/hello.rt" <<'PROGRAM'
fn main() {
    println!("Hello, world!");
}
PROGRAM
built=$root/rattle/build/built
crates='core os access heap global alloc std'
library=()
for crate in $crates; do library+=("$crate=$built/$crate.rti"); done
# build NAME SOURCE
build() {
  "$root/rattle/build/rattle" build --unproved --library-crates ${crates// /,} --crate-name "$1" \
    --output "$dir/programs/$1" "${library[@]}" "$1=$2,core,std"
}
cd "$dir/programs"
build hello "$dir/programs/hello.rt"
[ "$(./hello)" = 'Hello, world!' ] || fail "hello printed something else"
echo "hello: built and ran"
build cat "$root/rattle/tests/programs/cat/src/main.rt"
head -c 3000000 /dev/urandom > in
./cat < in > out || fail "cat ended with $?"
cmp in out || fail "cat changed its input"
echo "cat: built and ran, 3000000 bytes came back the same"

proved=$root/rattle/build/proved
if [ ! -d "$proved" ]; then
  echo "PASSED, but NO PROOF WAS CHECKED: the release has no rattle/build/proved, and both were built with --unproved."
  exit
fi

# theorem.args and verdict.args are Bazel's command lines for cat, with paths below this folder. For another program
# the crate's name, its source and the output change, and it has no files of specs/ or proofs/.
cd "$proved"
mapfile -t theorem < theorem.args
mapfile -t verdict < verdict.args
rattle=$root/rattle/build/rattle
# after OPTION WORD.. prints the word after OPTION.
after() {
  local option=$1
  shift
  while [ "$1" != "$option" ]; do shift; done
  echo "$2"
}
theorem_file=$(after --output "${theorem[@]}")
program=$(after --output "${verdict[@]}")
mkdir -p "$theorem_file.cache" "$program.cache"

"$rattle" "${theorem[@]}" || fail "cat's theorem"
"$rattle" "${verdict[@]}" || fail "cat's verdict"
"$program" < "$dir/programs/in" > "$dir/programs/out" || fail "the proved cat ended with $?"
cmp "$dir/programs/in" "$dir/programs/out" || fail "the proved cat changed its input"
echo "cat: VERDICT, and it ran"

# hello FILE WORD.. is the command line with cat's own words replaced.
for i in "${!theorem[@]}"; do
  case ${theorem[i]} in
    "$theorem_file") theorem[i]=bin/hello.theorem ;;
    tests/programs/cat/src/main.rt) theorem[i]=$dir/programs/hello.rt ;;
    cat) theorem[i]=hello ;;
  esac
done
words=()
for ((i = 0; i < ${#theorem[@]}; i++)); do
  case ${theorem[i]} in
    --antt | --spec) i=$((i + 1)) ;;
    *) words+=("${theorem[i]}") ;;
  esac
done
for i in "${!verdict[@]}"; do
  case ${verdict[i]} in
    "$theorem_file") verdict[i]=bin/hello.theorem ;;
    "$program") verdict[i]=bin/hello ;;
    cat) verdict[i]=hello ;;
  esac
done
"$rattle" "${words[@]}" || fail "hello's theorem"
"$rattle" "${verdict[@]}" || fail "hello's verdict"
[ "$(bin/hello)" = 'Hello, world!' ] || fail "the proved hello printed something else"
echo "hello: VERDICT, and it ran"

# A cat that ends with 1 after it copied everything breaks what its main ensures.
mapfile -t theorem < theorem.args
sed -i 's/Ok(()) => 0,/Ok(()) => 1,/' tests/programs/cat/src/main.rt
grep -q 'Ok(()) => 1,' tests/programs/cat/src/main.rt || fail "couldn't break cat"
! "$rattle" "${theorem[@]}" > "$dir/broken.log" 2>&1 || fail "a cat that breaks its contract got a theorem"
echo "a cat that breaks its contract: refused, $(grep -m1 -i error "$dir/broken.log")"
echo "PASSED: the contracts of cat and hello are proved of their MIR"
