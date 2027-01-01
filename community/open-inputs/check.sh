#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Compare a built generator with digests of the pinned Python program's stdout.
set -euo pipefail

if [[ $# != 1 || ! -x $1 || ! -f $1 ]]; then
    echo "Usage: bash check.sh PATH_TO_INPUTS_EXECUTABLE" >&2
    exit 2
fi
program=$1
[[ $program == */* ]] || program=./$program
if command -v sha256sum >/dev/null; then
    hash=(sha256sum)
else
    hash=(shasum -a 256)
fi

output=$(mktemp)
trap 'rm -f -- "$output"' EXIT
check() {
    local expected=$1 digest
    shift
    "$program" "$@" > "$output"
    digest=$("${hash[@]}" < "$output")
    if [[ ${digest%% *} != "$expected" ]]; then
        printf 'COUNT=%s expected %s, got %s\n' "${1-default}" "$expected" "${digest%% *}" >&2
        exit 1
    fi
    printf 'COUNT=%s matched %s rows\n' "${1-default}" "$(awk 'END { print NR }' "$output")"
}

empty=e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
check "$empty" -1
check "$empty" 0
check 72923e6f8e1caedc8c87fbc04d6d58358b0cae1b480614ef94a297a49893e1b6 1
check 45a9c3fb7627ef93114f64c13466b906c69459d11b43afe8f4a7d97247550080 2
check 5d26a6066d43bb49703491440a3ba854af1733ca2a5d03d506a2d28138c6de18 17
check 8528ae99000ad07e42fab5b8f8e4780342b8cde4dfd64cad418c835614f77afb
check eb2afd7c0ab6588a3ed25f4a426b373e49229390671c8cb793757302edd9ed48 2000
