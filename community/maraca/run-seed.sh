#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run the pinned hello_rattle test and a deliberately wrong expectation on Apple Silicon.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: $0 KIT" >&2; exit 2; }
kit=$(cd "$1" && pwd -P)
root=$(cd "$(dirname "$0")/../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

rev=ad70537ad38947726a5d8cc9ec9b6124e18264c8
curl -fsSL "https://raw.githubusercontent.com/apenugon/maraca/$rev/src/main.rs" -o main.rs
echo 'a1961f5525054a879523ffcec5e5c01c73ca83f0e4c1b561dd693cb44144f54a  main.rs' | shasum -a 256 -c -
python3 -IB - <<'PY'
from pathlib import Path

source = Path("main.rs").read_text(encoding="utf-8")
template = source.split("fn bin_template(", 1)[1].split('r#"', 1)[1].split('"#', 1)[0]
seed = template.format(name="hello_rattle")
seed = seed.replace('targets("x86_64-linux")', 'targets("x86_64-linux", "aarch64-linux")')
control = seed.replace("checked_add(i64::MAX, 1), None", "checked_add(i64::MAX, 1), Some(0)")
if seed == control:
    raise SystemExit("Missing overflow assertion")
Path("seed.rt").write_text(seed, encoding="utf-8")
Path("control.rt").write_text(control, encoding="utf-8")
PY

# Use this checkout's --image linker without modifying an older installed kit.
mkdir bin
ln -s "$kit/lib" lib
ln -s "$kit/bin/rattle-bootstrap" bin/rattle-bootstrap
sh "$root/macos/native/build.sh" "$work"

libs=(--library-crates core,os,access,heap,global,alloc,std)
deps=(--interface lib/core.interface --codegen-interface lib/core.codegen-interface
      --interface lib/std.interface --codegen-interface lib/std.codegen-interface)
seed=("${libs[@]}" "${deps[@]}" --crate-name hello_rattle --tests)
compiler="$kit/bin/rattle-bootstrap"

run_case() {
    local case_name=$1 expected=$2 status=0 id name
    "$kit/bin/rattle-host" test-list "${seed[@]}" --output tests.txt "$case_name.rt"
    read -r id name < tests.txt
    if [[ $(wc -l < tests.txt) -ne 1 || "$name" != hello_rattle::test_checked_add || ! "$id" =~ ^[0-9a-f]+$ ]]; then
        echo "Expected only hello_rattle::test_checked_add" >&2
        exit 1
    fi
    "$compiler" interface "${seed[@]}" --output seed.rti --codegen-output seed.rtc "$case_name.rt"
    "$compiler" object "${seed[@]}" --baseline --output seed.object "$case_name.rt"
    "$compiler" object "${libs[@]}" "${deps[@]}" --crate-name test_harness --baseline \
        --interface seed.rti --codegen-interface seed.rtc --output harness.object \
        "$root/rattle/bazel/harness/plain.rt"
    "$compiler" link "${libs[@]}" --crate-name test_harness --unproved --output harness.elf \
        lib/{core,os,access,heap,global,alloc,std}.object seed.object harness.object
    bin/rattle-native --image harness.elf -o "$case_name"
    # The control panics via SIGILL. Keep the harness's stderr and omit Bash's signal report.
    { "./$case_name" "$id" 2>&3 || status=$?; } 3>&2 2>/dev/null
    echo "$case_name $id $name exited $status (expected $expected)"
    [[ "$status" == "$expected" ]]
}

run_case seed 50
run_case control 132
