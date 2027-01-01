#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Compile with the AArch64 Linux C toolchain, optionally package for a guest.
set -eu
dest=${1:?pass an empty output directory}
src=$(dirname "$0")
cc -O2 -Wall -Wextra -Werror -static -Wl,-z,max-page-size=65536,-e,capture \
    "$src/entry.S" "$src/inspect.c" -o "$dest/inspect"
cc -O2 -Wall -Wextra -Werror -static -Wl,-z,max-page-size=65536 \
    "$src/launch.c" -o "$dest/launch"
printf '%s\n' '#!/bin/sh' 'set -eu' './launch 500' > "$dest/run.sh"
