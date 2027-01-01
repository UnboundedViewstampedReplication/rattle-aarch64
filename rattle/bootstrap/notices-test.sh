#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Runs notices.sh with a made-up toolchain, cargo and crates, so it needs no network and no build, and checks
# that it reads the standard library and the crates of the machine that it runs on, or of RATTLE_MUSL.
# Usage: bootstrap/notices-test.sh. It needs GNU tools, as notices.sh does.

set -euo pipefail
export LC_ALL=C
unset RATTLE_MUSL

here=$(cd "$(dirname "$0")" && pwd)
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
mkdir -p "$t"/{bin,registry,antt/third_party,x86-model,rattle/bootstrap/image,tc/share/doc/rust/licenses}
cp "$here/notices.sh" "$here/notices.md" "$t/rattle/bootstrap/"
printf '[dependencies]\nalpha = "1"\n' > "$t/rattle/bootstrap/image/Cargo.toml"
echo text | tee "$t/rattle/LICENSE" "$t/antt/LICENSE" "$t/antt/NOTICE.md" "$t/antt/third_party/LICENSE" "$t/x86-model/LICENSE" \
  "$t/tc/share/doc/rust/COPYRIGHT-library.html" > /dev/null
for license in Apache-2.0 BSD-2-Clause LLVM-exception MIT NCSA Unicode-3.0; do
  echo text > "$t/tc/share/doc/rust/licenses/$license.txt"
done

# The standard library of each machine holds a crate that the other one doesn't.
for pair in x86_64:only_x86-2.0.0 aarch64:only_arm-3.0.0; do
  mkdir -p "$t/tc/lib/rustlib/${pair%:*}-unknown-linux-musl/lib"
  echo "/rust/deps/${pair#*:}/" > "$t/tc/lib/rustlib/${pair%:*}-unknown-linux-musl/lib/libstd.rlib"
  : > "$t/tc/lib/rustlib/${pair%:*}-unknown-linux-musl/lib/libstd.rmeta"
done
for crate in alpha-1.0.0 only_x86-2.0.0 only_arm-3.0.0 compiler_builtins-0.1.160; do
  mkdir "$t/registry/$crate"
  echo 'license = "MIT"' > "$t/registry/$crate/Cargo.toml"
  echo "license of $crate" > "$t/registry/$crate/LICENSE"
done

cat > "$t/bin/uname" <<'END'
#!/bin/sh
echo "$MACHINE"
END
cat > "$t/bin/rustc" <<'END'
#!/bin/sh
case $1 in --version) echo 'rustc 0.0.0 (made up)' ;; *) echo "$FAKE/tc" ;; esac
END
# Refuses a target other than WANT.
cat > "$t/bin/cargo" <<'END'
#!/bin/bash
command=$1
target= manifest=
while [ $# != 0 ]; do
  case $1 in --target | --filter-platform) target=$2 ;; --manifest-path) manifest=$2 ;; esac
  shift
done
[ "$command" = fetch ] || [ "$target" = "$WANT" ] || { echo "cargo $command for $target, not $WANT" >&2; exit 1; }
case $command in
  fetch) : > Cargo.lock ;;
  tree) echo 'alpha v1.0.0' ;;
  metadata)
    read -r name version < <(sed -En 's/^([a-z0-9_-]+) = \{ version = "=([0-9.]+)".*/\1 \2/p' "$manifest")
    echo "{\"manifest_path\":\"$FAKE/registry/$name-$version/Cargo.toml\"}" ;;
esac
END
chmod +x "$t/bin"/*

# run MACHINE TRIPLE CRATE [RATTLE_MUSL]
run() {
  env PATH="$t/bin:$PATH" FAKE="$t" MACHINE="$1" WANT="$2" ${4:+RATTLE_MUSL=$4} "$t/rattle/bootstrap/notices.sh" > "$t/log" 2>&1 ||
    { echo "notices_test: notices.sh failed on $1:" >&2; cat "$t/log" >&2; exit 1; }
  got=$(sed -n 's/^| \([a-z0-9_-]*\) | [0-9.]* |.*/\1/p' "$t/rattle/build/notices/README.md" | tr '\n' ' ')
  want="alpha compiler_builtins $3 "
  [ "$got" = "$want" ] || { echo "notices_test: on $1${4:+ with RATTLE_MUSL=$4}, crates '$got', not '$want'" >&2; exit 1; }
}

run x86_64 x86_64-unknown-linux-musl only_x86
run aarch64 aarch64-unknown-linux-musl only_arm
run arm64 aarch64-unknown-linux-musl only_arm
run x86_64 aarch64-unknown-linux-musl only_arm aarch64-unknown-linux-musl
echo "notices_test: passed"
