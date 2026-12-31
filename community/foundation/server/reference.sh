#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build the one unwind-only case with rustc, as in Foundation stack/test.sh.
set -euo pipefail
out=$1
rustc -Vv
deps=()
for crate in http http2 runtime; do
    rustc --edition 2024 --crate-type rlib --crate-name "$crate" "stack/$crate/src/lib.rs" -o "$out/lib$crate.rlib"
    deps+=(--extern "$crate=$out/lib$crate.rlib")
done
rustc --edition 2024 --test --crate-name server -L "$out" "${deps[@]}" stack/server/src/lib.rs -o "$out/server-rust"
"$out/server-rust" --list > "$out/rust-tests.txt"
grep -F '157 tests,' "$out/rust-tests.txt"
