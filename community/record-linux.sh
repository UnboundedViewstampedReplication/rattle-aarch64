#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run only the pinned inputs from .github/workflows/github-hardware.yml.
set -euo pipefail
export LC_ALL=C
unset CDPATH
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 1 && -n $1 ]] || fail "Usage: bash community/record-linux.sh NEW_DIRECTORY"
[[ $(uname -s)-$(uname -m) == Linux-aarch64 ]] || fail "Requires Linux on aarch64."
[[ $(/usr/bin/gcc -dumpmachine) == aarch64-linux-gnu ]] || fail "Requires native /usr/bin/gcc."

out=$1
[[ $out == /* ]] || out=$PWD/$out
[[ ! -e $out && ! -L $out ]] || fail "Output already exists: $out"
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
revision=$(git -C "$root" rev-parse --verify HEAD)
work=$(mktemp -d)
cd "$work"
work=$PWD
trap 'rm -rf -- "$work"' EXIT

cp "$root/rattle/compiler/backend/aarch64/model/tests/vectors/record.c" .
python3 -IB "$root/community/compare.py" --export > cases.tsv
cut -f1-7 cases.tsv > input.cases
# The recorder executes the instruction words. Check all three files first.
sha256sum -c - <<'HASHES'
692dde8558038cefb8794ff93422e89cbc24a3373bc3c39876163fbf0b1b4758  record.c
6cb4d55475d511a5326f6ba28961637b2edce4b2c0abe23b26ada9f2a3ddcdea  cases.tsv
6fef141154769281af923d2c061d5156ccb1eaa953f34ba9e57cf909034b139b  input.cases
HASHES
[[ $(wc -l < cases.tsv) -eq 35 ]] || fail "Expected 35 archived cases."

/usr/bin/gcc -O2 -static -fno-stack-protector -Wall -Wextra -o record record.c
header=$(readelf -h record)
grep -E 'Class:[[:space:]]+ELF64$' <<< "$header"
grep -E 'Machine:[[:space:]]+AArch64$' <<< "$header"

mkdir -- "$out"
{
    printf 'commit=%s\n' "$revision"
    date -u '+utc=%Y-%m-%dT%H:%M:%SZ'
    uname -srm
    awk '/^CPU (implementer|part)[[:space:]]*:/ && !seen[$2]++ {print $2 "=" $NF}' /proc/cpuinfo
    printf 'page_bytes=%s\n' "$(getconf PAGESIZE)"
    printf 'gcc=%s\n' "$(/usr/bin/gcc -dumpfullversion)"
    sha256sum record
} > "$out/device.txt"

./record input.cases first.tsv
./record input.cases second.tsv
cp record.c cases.tsv input.cases first.tsv second.tsv "$out/"
(cd "$out" && sha256sum device.txt record.c cases.tsv input.cases first.tsv second.tsv > SHA256SUMS)
printf 'Evidence saved in %s\n' "$out"

status=0
for run in first.tsv second.tsv; do
    printf '%s\n' "$run"
    python3 -IB "$root/community/compare.py" "$run" || status=1
done
cmp first.tsv second.tsv || status=1
exit "$status"
