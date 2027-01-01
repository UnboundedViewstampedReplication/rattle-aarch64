#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# From the Foundation checkout, build its own bootstrap with its published seed.
# Recipe adapted from BackendCat/rattle tools/linux-arm64-2/bootstrap.sh
# at 94e913b2da9c1130c83fcadffdaeb7ad9977ce75, Open Rattle contributors, Apache-2.0.
set -eo pipefail
test "$(uname -m)" = x86_64
mkdir -p rattle/build/stage1
seed=$(mktemp -d)
trap 'rm -rf "$seed"' EXIT
curl -fsSL --retry 3 https://github.com/rattle-foundation/rattle/releases/download/v0.1.0-preview.4/rattle-x86_64-linux.tar.xz -o "$seed/release.tar.xz"
echo "28c8ecdd1abdf68c17d87b962b176458b3c00cf6e19b6eb7bab692b1baa77ef8  $seed/release.tar.xz" | sha256sum -c -
tar -xJf "$seed/release.tar.xz" --strip-components=1 -C "$seed" rattle-x86_64-linux/{rattle,antt}
cd rattle
export PATH="$seed:/usr/bin:/bin"
source bootstrap/steps.sh
python3 -B bootstrap/macos/generate_mounts.py
python3 -B bootstrap/macos/generate_sources.py "$seed/antt"
compile "$seed/rattle" build/stage1 compiler/cli/bootstrap
link "$seed/rattle" build/stage1 bootstrap
sha256sum build/stage1/bootstrap
