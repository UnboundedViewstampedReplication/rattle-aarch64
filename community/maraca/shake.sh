#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run in the root of a trusted standalone binary starter.
set -eu
if [[ ${1:-} == --also-rattle-mac ]]; then
    shift
    extra=yes
else
    extra=no
fi
if [[ $# != 1 || ! -f $1/maraca.toml ]]; then
    echo "usage: $0 [--also-rattle-mac] PROJECT_DIRECTORY" >&2
    exit 2
fi
CDPATH= cd -- "$1"
maraca shake
if [[ $extra == yes ]]; then
    echo 'Additional Mac tests outside the Maraca certificate (unproved)' >&2
    rattle-mac test --list || exit 2
    rattle-mac test
fi
