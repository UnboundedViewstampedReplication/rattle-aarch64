#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Print the three fields for issue 84. Nothing is sent.
set -eu
export LC_ALL=C

fail() { printf '%s\n' "$1" >&2; exit 1; }
usage() { fail 'Usage: sh community/flags/collect.sh "Board model" (optional on Pi 4 and Pi 5)'; }

[ "$#" -le 1 ] || usage
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || fail 'Requires AArch64 Linux.'

if [ "$#" -eq 1 ]; then
    model=$1
else
    # Only report known models. Never copy arbitrary device tree text.
    [ -r /proc/device-tree/model ] || usage
    case $(tr -d '\000' < /proc/device-tree/model) in
        'Raspberry Pi 4 Model B'*) model='Raspberry Pi 4 Model B' ;;
        'Raspberry Pi 5 Model B'*) model='Raspberry Pi 5 Model B' ;;
        *) usage ;;
    esac
fi
case $model in
    *[![:print:]]*|-*) usage ;;
    *[[:alnum:]]*) ;;
    *) usage ;;
esac

pages=$(getconf PAGESIZE)
case $pages in ''|0*|*[!0-9]*) fail 'Invalid page size.' ;; esac

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
cc -march=armv8-a "$(dirname "$0")/linux.c" -o "$tmp/flags"
flags=$("$tmp/flags")
case $flags in
    LSE=[01]' FlagM='[01]' FlagM2='[01]) ;;
    *) fail 'Unexpected output from linux.c.' ;;
esac
printf 'Model: %s\nPAGESIZE: %s\n%s\n' "$model" "$pages" "$flags"
