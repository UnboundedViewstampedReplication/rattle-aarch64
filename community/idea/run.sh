#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# A local External Tool. Keep the default proof check and the program's exit status.
set -eu

if [ "$#" -ne 2 ] || [ ! -x "$1" ] || [ ! -f "$2" ]; then
    echo 'Usage: run.sh /path/to/rattle-mac /path/to/program.rt' >&2
    exit 2
fi
case "$2" in
    /*.rt) ;;
    *) echo 'Select a saved .rt program by its absolute path.' >&2; exit 2 ;;
esac

out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
"$1" "$2" -o "$out/program" --run
