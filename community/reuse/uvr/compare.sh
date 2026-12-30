#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build the two development libraries once, then test exactly what will be saved.
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1

fail() { echo "compare.sh: $*" >&2; exit 1; }
args=()
if [[ ${1:-} == --preview3 ]]; then
    args+=(--preview3)
    shift
    pin=5543430c9a63f867156b78238e620887442085f1
    digest=a091973a863e2bcfa501f8ce8255396d596642acefe4b2a058d99491007247bd
else
    pin=d2b5618580957cf53fb0bb60079857e06c39df39
    digest=${PREVIEW1_SHA256:-}
fi
[[ $# == 2 || $# == 3 ]] || fail "usage: compare.sh [--preview3] UVR_REPO CACHE [NEW_PAIR_DIR]"
[[ $digest =~ ^[0-9a-f]{64}$ ]] || fail "set PREVIEW1_SHA256 from the trusted compiler build"
here=$(cd "$(dirname "$0")" && pwd)
port=$(git -C "$here" rev-parse --show-toplevel)
uvr=$(git -C "$1" rev-parse --show-toplevel)
rev=$(git -C "$uvr" rev-parse --verify HEAD)
entry=$(git -C "$uvr" ls-tree "$rev" -- rattle/vendor/rattle)
if [[ $pin == d2b5618* ]]; then
    [[ $entry == "160000 commit $pin"$'\t'rattle/vendor/rattle ]] || fail "expected UVR's Preview 1 gitlink"
fi
[[ $(uname -s) == Linux && $(uname -m) == aarch64 && $(getconf PAGESIZE) == 4096 ]] ||
    fail "requires ARM64 Linux with 4 KiB pages"
grep -qw atomics /proc/cpuinfo || fail "requires LSE atomics"
if [[ $# == 2 ]]; then
    root=${XDG_CACHE_HOME:-$HOME/.cache}/uvr-arm64/$pin/$digest
    mkdir -p "$root"
    if [[ -d $root/$rev ]]; then
        echo "Replaying local pair $root/$rev"
        exec bash "$here/replay.sh" "${args[@]}" "$uvr" "$root/$rev"
    fi
    set -- "$1" "$2" "$root/$rev"
fi
cache=$(realpath "$2")
[[ -s $cache/notices/README.md ]] || fail "keep the compiler notices with the cache"
[[ ! -e $3 && ! -L $3 ]] || fail "choose a new output directory"
out=$(realpath -m "$3")
work=$(mktemp -d)
stage=
trap 'rm -rf "$work" "$stage"' EXIT

work=$(realpath "$work")
stage=$(mktemp -d "$(dirname "$out")/.uvr.XXXXXXXX")
cd "$work"
install -m 755 "$cache/rattle" compiler
printf '%s  compiler\n' "$digest" | sha256sum -c - || fail "compiler SHA-256 mismatch"
echo "UVR $rev, Rattle $pin, compiler cache hit $digest"
# Always build the committed source. Local edits and previous build outputs stay out.
mkdir app
git -C "$uvr" archive "$rev" | tar -xf - -C app
cd app
cargo build --locked --features c-abi --lib --target-dir "$work/target"
cd "$work"
cp target/debug/libuvr.so "$stage/"

crates=(core os access heap global alloc std)
deps=()
objects=()
compile() {
    local action=$1
    shift
    "$work/compiler" "$action" --library-crates core,os,access,heap,global,alloc,std "$@"
}
git -C "$port" archive "$pin" rattle/library | tar -xf -
for crate in "${crates[@]}"; do
    src="rattle/library/$crate/src/lib.rt"
    step=(--crate-name "$crate" "${deps[@]}")
    compile interface "${step[@]}" --output "$crate.rti" "$src"
    compile codegen-interface "${step[@]}" --output "$crate.rtc" "$src"
    compile object --baseline "${step[@]}" --output "$crate.rto" "$src"
    deps+=(--interface "$crate.rti" --codegen-interface "$crate.rtc")
    objects+=("$crate.rto")
done
compile object --baseline --crate-name uvr_core "${deps[@]}" \
    --output uvr_core.rto app/rattle/examples/uvr-core/src/lib.rt
compile imports --crate-name uvr_core --output imports.o "${objects[@]}" uvr_core.rto
cc -shared -Wl,-z,nodelete -o image.so imports.o -lpthread
compile link --unproved --crate-name uvr_core --output "$stage/uvr_core_lib" \
    --image image.so "${objects[@]}" uvr_core.rto

cd "$stage"
printf '%s\n' "$rev" > UVR_COMMIT
printf '%s\n' "$pin" > RATTLE_COMMIT
printf '%s\n' "$digest" > COMPILER_SHA256
sha256sum libuvr.so uvr_core_lib UVR_COMMIT RATTLE_COMMIT COMPILER_SHA256 > SHA256SUMS
bash "$here/replay.sh" "${args[@]}" "$uvr" "$stage"
mv -Tn "$stage" "$out"
[[ ! -e $stage ]] || fail "output directory appeared during build"
echo "Saved development pair $out after ${SECONDS}s"
