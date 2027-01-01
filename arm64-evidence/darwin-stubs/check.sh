#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh: the statements and proofs of this crate, then the words of a Mac program against them.
# usage: KIT=/path/to/kit ./check.sh
# It writes only to folders of its own, which stay behind.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
checker=$here/checker.py
kit=${KIT:?set KIT to an installed kit}
export KIT
work=$(mktemp -d)
python3 -I -B "$checker" "$here"
"$kit/bin/rattle-native" "$here/../../macos/hello.rt" -o "$work/hello"
python3 -I -B "$here/fixture.py" "$checker" "$work/hello"
