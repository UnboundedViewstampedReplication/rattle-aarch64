#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Packs a release for AArch64 Linux: under rattle/build/ a compiler, the library that `rattle build` links, and, if
# given, the proof results and the notices, with the library's sources, cat as an example and the licenses. Upstream
# takes build/rattle and build/checked.tar.gz into a checkout; the folder's rattle/build goes there the same way.
# The same inputs give the same bytes.
#
#   pack-release.sh [--checked checked.tar.gz] [--proved FOLDER] [--notices FOLDER] --built-by TEXT \
#     COMMIT COMPILER OUTPUT_FOLDER
#
# FOLDER of --proved is what bootstrap/prove-release.sh wrote: with it the release can give a program its verdict.
# Instead of COMMIT, the file that `git archive COMMIT` wrote also does, where there is no repository.
#
# COMPILER is build/rattle of COMMIT, or of a commit whose compiler has the same sources; TEXT says how it was built.
# checked.tar.gz is what bootstrap/pack-checked.sh wrote with that compiler. GIT_DIR names the repository if the
# current folder isn't in it. Without --notices the archive isn't fit to hand on, and MANIFEST says so.

set -euo pipefail
shopt -s inherit_errexit
export LC_ALL=C
umask 022

die() {
  echo "pack-release.sh: $1" >&2
  exit 1
}

checked='' notices='' proved='' built_by=''
while [[ ${1-} == --* ]]; do
  case $1 in
    --checked) checked=$(realpath "$2") ;;
    --notices) notices=$(realpath "$2") ;;
    --proved) proved=$(realpath "$2") ;;
    --built-by) built_by=$2 ;;
    *) die "unknown option $1" ;;
  esac
  shift 2
done
[ $# = 3 ] && [ -n "$built_by" ] || die "usage: [--checked FILE] [--proved FOLDER] [--notices FOLDER] --built-by TEXT COMMIT COMPILER OUTPUT_FOLDER"
[[ $built_by != *$'\n'* ]] || die "TEXT has to be one line"

sources=''
if [ -f "$1" ]; then
  sources=$(realpath "$1")
  commit=$(head -c 1024 "$sources" | grep -ao 'comment=[0-9a-f]\{40\}' | cut -d= -f2)
  time=$(TZ=UTC0 date -d "$(TZ=UTC0 tar -tvf "$sources" --full-time LICENSE | awk '{ print $4 " " $5 }')" +%s)
else
  commit=$(git rev-parse --verify "$1^{commit}")
  time=$(git show -s --format=%ct "$commit")
fi
compiler=$(realpath "$2")
[ "$(od -An -tx1 -j18 -N2 "$compiler" | tr -d ' ')" = b700 ] || die "$2 isn't an AArch64 executable"
mkdir -p "$3"
output=$(realpath "$3")
name=rattle-${commit:0:10}-aarch64-linux

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
root=$work/$name
mkdir -p "$root" "$work/home"
paths=(LICENSE NOTICE antt/LICENSE antt/NOTICE.md rattle/LICENSE rattle/NOTICE rattle/README.md
  rattle/bootstrap/{LICENSE-MUSL,LICENSE-LIBUNWIND,notices.md} rattle/library rattle/tests/programs/cat)
if [ -n "$sources" ]; then
  tar -xf "$sources" -C "$root" "${paths[@]}"
else
  git -C "$(git rev-parse --absolute-git-dir)" archive "$commit" -- "${paths[@]}" | tar -x -C "$root"
fi
build=$root/rattle/build
mkdir -p "$build/built"
install -m 755 "$compiler" "$build/rattle"
[ -z "$checked" ] || install -m 644 "$checked" "$build/checked.tar.gz"
[ -z "$notices" ] || cp -r "$notices" "$build/notices"
[ -z "$proved" ] || cp -r "$proved" "$build/proved"

# The library in the form that `rattle build` takes beside a program, by the steps of bazel/rules.bzl. Paths are
# relative and the environment is empty, so that no file holds anything of this machine.
crates='core os access heap global alloc std'
all=${crates// /,}
(
  cd "$root/rattle/library"
  out=../build/built
  interfaces=() codegen=() bodies=()
  for crate in $crates; do
    run() {
      env -i HOME="$work/home" ../build/rattle "$1" --crate-name "$crate" --library-crates "$all" "${@:2}"
    }
    source=$crate/src/lib.rt
    run interface --output $out/$crate.rti --codegen-output $out/$crate.rtc "${interfaces[@]}" "${codegen[@]}" $source
    run bodies --output $out/$crate.rtb --export-output $out/$crate.rtg "${interfaces[@]}" "${codegen[@]}" $source
    run object --threads 2 --output $out/$crate.rto -O3 $out/$crate.rtb "${bodies[@]}" 2> "$work/$crate.log" ||
      { cat "$work/$crate.log" >&2; exit 1; }
    [ -s $out/$crate.rto ] || die "no object for $crate"
    # `build` takes the object of a crate that is already built under this name.
    cp $out/$crate.rto $out/$crate.rts
    interfaces+=(--interface $out/$crate.rti) codegen+=(--codegen-interface $out/$crate.rtc) bodies+=($out/$crate.rtb)
  done
)

# MANIFEST names every other file and link.
(
  cd "$root"
  echo "commit $commit"
  echo "compiler $(sha256sum < rattle/build/rattle | cut -d' ' -f1)"
  echo "compiler-built-by $built_by"
  echo "packed-by rattle/bootstrap/pack-release.sh; library: rattle interface, bodies, object -O3"
  echo "proof-results $([ -n "$checked" ] && echo rattle/build/checked.tar.gz || echo none)"
  echo "verdicts $([ -n "$proved" ] && echo rattle/build/proved || echo none)"
  echo "notices $([ -n "$notices" ] && echo rattle/build/notices || echo "no license notices yet, not for handing on")"
  echo
  find . -type f ! -path ./MANIFEST -print0 | sort -z | xargs -0 sha256sum
  find . -type l -printf 'link %p -> %l\n' | sort
) > "$work/MANIFEST"
mv "$work/MANIFEST" "$root/MANIFEST"

tar --sort=name --mtime="@$time" --owner=0 --group=0 --numeric-owner --mode=u=rwX,go=rX --format=gnu \
  -cf - -C "$work" "$name" | gzip -n -6 > "$output/$name.tar.gz"
sha256sum "$output/$name.tar.gz"
