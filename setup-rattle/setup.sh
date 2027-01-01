#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
if [[ $(uname -s) != Darwin || $(uname -m) != arm64 ]] || (( $(sw_vers -productVersion | cut -d. -f1) < 26 )); then
  echo '::error::Rattle needs an Apple Silicon runner with macOS 26 or newer.'
  exit 1
fi

fail() { echo "::error::$1" >&2; exit 1; }

version=$RATTLE_VERSION
case "$version" in
  0.4.2)
    revision=0e910d7d09197437dfda7b296394e79f55ab779c
    digest=72a111c6b37e74c18753771eb380c32b9dcc4fc9631511f2f7251a6c7ecf5588 ;;
  0.4.1)
    revision=4e67040971a326c1611e0be476a2607f33e5ef61
    digest=12755ddf2b623675e4fbf113a965a8031010c227795b0173b6e839f948746edc ;;
  *) fail 'Select a pinned Rattle version, 0.4.2 or 0.4.1.' ;;
esac
case "$RATTLE_PROOF" in
  checked) mode=--prove ;;
  unproved) mode=--unproved ;;
  *) fail 'Choose checked or unproved for proof.' ;;
esac
for option in "$RATTLE_ADD_PATH" "$RATTLE_TESTS"; do
  [[ $option == true || $option == false ]] || fail 'Use true or false for add-to-path and run-tests.'
done
project=$RATTLE_PROJECT
if [[ -n $project ]]; then
  [[ $project == /* ]] || project="$PWD/$project"
  [[ -f $project && ( $project == *.rt || $project == *.crates ) ]] || fail 'Point project to an existing .rt or .crates file.'
fi
if [[ $RATTLE_TESTS == true ]]; then
  [[ -n $project && $version == 0.4.2 ]] || fail 'run-tests needs project and 0.4.2.'
fi

rack="$(brew --cellar)/rattle-arm64"
prefix="$rack/$version"
if [[ ! -d "$prefix" ]]; then
  if [[ -e "$rack" ]]; then
    echo "::error::Another Rattle installation exists. Use a clean runner for $version."
    exit 1
  fi
  tap=$(brew --repository parasxos/tap)
  if [[ ! -d "$tap" ]]; then
    brew tap parasxos/tap
    git -C "$tap" fetch origin "$revision"
    git -C "$tap" checkout --detach "$revision"
  fi
  if ! printf '%s  %s\n' "$digest" "$tap/Formula/rattle-arm64.rb" | shasum -a 256 -c -; then
    echo "::error::The existing tap lacks the pinned Rattle $version formula. Use a clean runner."
    exit 1
  fi
  brew install --skip-link parasxos/tap/rattle-arm64
fi
printf '%s  %s\n' "$digest" "$prefix/.brew/rattle-arm64.rb" | shasum -a 256 -c -

kit="$prefix/libexec"
work=$(mktemp -d "$RUNNER_TEMP/rattle.XXXXXXXX")
mac="$prefix/bin/rattle-mac"
if [[ -n ${RATTLE_SHARED_STORE:-} ]]; then
  export RATTLE_PROOF_CACHE="$RATTLE_SHARED_STORE"
fi
"$mac" "${project:-$kit/examples/hello.rt}" "$mode" -o "$work/program" 2>&1 | tee "$work/build.log"
if [[ $RATTLE_PROOF == checked ]]; then
  grep -Fxq 'Program MIR checked. No Mac process theorem covers the executable.' "$work/build.log" ||
    fail 'The build did not report a program MIR verdict.'
fi
if [[ -z $project ]]; then
  "$work/program" > "$work/output"
  printf 'Hello from ARM64\n' | diff -u - "$work/output"
  cat "$work/output"
fi
if [[ $RATTLE_TESTS == true ]]; then
  "$mac" test "$project" | tee "$work/test.log"
  printf 'test-log=%s\n' "$work/test.log" >> "$GITHUB_OUTPUT"
fi
if [[ $RATTLE_ADD_PATH == true ]]; then
  printf '%s\n' "$prefix/bin" >> "$GITHUB_PATH"
fi
printf 'prefix=%s\nkit=%s\nversion=%s\nprogram=%s\n' "$prefix" "$kit" "$version" "$work/program" >> "$GITHUB_OUTPUT"
if [[ -n ${RATTLE_SHARED_STORE:-} ]]; then
  python3 -IB "$GITHUB_ACTION_PATH/cache.py" report "$work/build.log" >> "$GITHUB_OUTPUT"
fi
