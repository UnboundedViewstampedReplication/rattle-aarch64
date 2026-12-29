#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Consumer replay. Developer tools below inspect completed output only.
set -eu
[ "$#" = 1 ] || { echo "usage: sh test.sh PREFIX" >&2; exit 2; }
src=$(CDPATH= cd -- "$(dirname -- "$0")"/.. && pwd -P)
prefix=$(CDPATH= cd -- "$1" && pwd -P)
driver=$prefix/bin/rattle-native
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
mkdir "empty path" "working directory"
cp "$src/hello.rt" 'working directory/example one.rt'
cp "$src/live/main.rt" 'working directory/score.rt'
cd "working directory"
# The kit bootstrap is resolved next to the driver, without any PATH lookup.
native() { PATH="$tmp/empty path" "$driver" "$@"; }
[ "$(native 'example one.rt' -o 'hello world' --run)" = 'Hello from ARM64' ]
native 'example one.rt' -o duplicate
cmp 'hello world' duplicate
[ "$(printf '42\n' | native score.rt -o game --run -- win)" = 52 ]
status=0
printf '42\n' | ./game invalid || status=$?
[ "$status" = 2 ]
for path in "$driver" 'hello world' game; do
    /usr/bin/codesign --verify --strict "$path"
    /usr/bin/otool -l "$path" | grep -Eq '^[[:space:]]*minos 26\.0$'
done
# No accidental replacement or publishing a program after a compiler error.
if native score.rt -o duplicate 2>error; then exit 1; fi
cmp 'hello world' duplicate
printf 'invalid input\n' > broken.rt
if native broken.rt -o broken 2>error; then exit 1; fi
test ! -e broken
# The compiler's message names the file that was given, also one that looks like an option.
for name in 'my bad.rt' '-dash.rt'; do
    printf 'fn main() {\n    let x: u32 = "a";\n}\n' > "./$name"
    if native "$name" -o broken 2>error; then exit 1; fi
    grep -qF -- "--> $name:2:18" error || grep -qF -- "--> ./$name:2:18" error
done
test ! -e broken
# A second file beside the input is found, and a missing one is named.
mkdir split
printf 'mod other;\nfn main() {\n    other::say();\n}\n' > split/app.rt
printf 'pub fn say() {\n    println!("from other");\n}\n' > split/other.rt
[ "$(native split/app.rt -o two-files --run)" = 'from other' ]
printf 'mod absent;\nfn main() {}\n' > split/lone.rt
if native split/lone.rt -o broken 2>error; then exit 1; fi
grep -qF -- "can't read ./absent.rt" error
# A name that would be one of the driver's own files has no .rt; 255 bytes is the longest.
if native program -o broken 2>error; then exit 1; fi
long=$(printf 'n%.0s' $(seq 252)).rt
cp 'example one.rt' "$long"
native "$long" -o long-name
cmp 'hello world' long-name
test ! -e broken
test -z "$(find . -name '.rattle.*' -print)"
echo "PASS native single-file builds, empty PATH, matching bytes, stdin, argv, status, signatures and failure cleanup"
