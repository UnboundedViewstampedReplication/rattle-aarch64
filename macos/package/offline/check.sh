#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run on a Mac with the pinned 0.4.2 release. The offline half has no network.
set -eu
cd -- "$(dirname "$0")"
repo=$(cd ../../.. && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
/usr/bin/python3 -IB kit.py pack "${1:?pass the installed libexec path}" "$tmp/rattle.zip" > "$tmp/sha"
cp kit.py "$tmp"
cd "$tmp"
mkdir home
env -i HOME="$PWD/home" PATH=/usr/bin:/bin:/usr/sbin:/sbin \
    /usr/bin/sandbox-exec -D ROOT="$repo" -p '(version 1)(allow default)(deny network*)
        (deny file-read* (subpath "/opt/homebrew") (subpath (param "ROOT")))' /bin/sh -eu <<'TEST'
kit="$HOME/My Rattle"
if /usr/bin/python3 -IB kit.py install rattle.zip wrong "$kit" 2>log; then exit 1; fi
grep -F 'archive checksum mismatch' log
test ! -e "$kit"
/usr/bin/python3 -IB kit.py install rattle.zip "$(cut -d' ' -f1 sha)" "$kit"
"$kit/rattle-mac" "$kit/examples/hello.crates" --prove -o hello 2>proof
grep -F 'Program MIR checked.' proof
test "$(./hello)" = 'Hello from ARM64'
"$kit/rattle-mac" test "$kit/test/app.crates" >tests
grep -F 'ok      app::sum_of_squares' tests
"$kit/bin/rattle-live" --prefix
"$kit/bin/rattle-trace" --help >/dev/null
echo 'changed' >> "$kit/test/main.rt"
if /usr/bin/python3 -IB kit.py verify "$kit" 2>log; then exit 1; fi
grep -F 'files differ' log
TEST
