#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root on Apple Silicon. Keep going after a
# failed test so every script gets a result on each hosted runner.
set -eu
if [ "${1:-}" = runtime ]; then
  sw_vers
  sysctl -n machdep.cpu.brand_string
  rustup run stable rustc --version
  (cd macos && python3 -B -c 'import macho; print(macho.sdk(), macho.find_lld())')
  test "$(uname -m)" = arm64
  test "$(sw_vers -productVersion | cut -d. -f1)" = "${2:?expected macOS major version}"
  python3 rattle/compiler/backend/aarch64/macos/test-runtime.py
  exit 0
fi
failed=0
for script in \
    macos/test_cross.py \
    macos/test_compare.py \
    macos/optimizer/test_translator.py \
    macos/test_macho.py \
    macos/test_reach.py \
    macos/test_sections.py \
    macos/test_collisions.py \
    macos/library/test_parts.py \
    macos/frames/test_frames.py \
    macos/bootstrap/test_bootstrap.py \
    macos/bootstrap/test_cache.py \
    macos/test_live.py \
    macos/locking/test_check.py \
    macos/workload/test_check.py \
    macos/random/test_corpus.py \
    macos/repeat/test_stress.py \
    macos/printing/test_check.py \
    macos/replies/test_replies.py \
    macos/declarations/test_audit.py \
    macos/raytracer/test_check.py \
    macos/live/test_mcp.py \
    macos/live/test_step.py \
    macos/page/test_keep.py \
    macos/pauses/test_measure.py \
    macos/package/test_package.py \
    macos/test_unproved.py \
    macos/package/dev/test_release.py \
    macos/package/dev/test_default.py \
    macos/package/dev/test_proofs.py \
    macos/test_validate.py \
    macos/from-antt/test_stage1.py \
    macos/rebuild/test_rebuild.py \
    macos/trace/test_trace.py \
    macos/checks/test_developer.py \
    macos/inspect/test_show.py \
    macos/python/test_python.py \
    macos/ffi/test.py \
    macos/ffi/llvm/test_llvm_ffi.py \
    macos/python/test_llvm_bridge.py \
    macos/status.py \
    macos/test_doctor.py \
    macos/test_status.py \
    macos/package/test_bottle.py \
    macos/hosted/test_hosted.py \
    macos/hosted/test_generations.py \
    macos/hosted/test_resume.py \
    macos/hosted/test_mixed.py \
    macos/manifest/test_foreign.py \
    macos/hosted/test_modes.py \
    macos/hosted/test_sessions.py \
    macos/latency/test_latency.py \
    macos/faults/test_faults.py \
    macos/smoke/test_smoke.py \
    macos/features/test_features.py \
    macos/llvm/test_llvm.py \
    macos/contracts/test_build_llvm.py
do
  echo "::group::$script"
  if ! python3 -B "$script"; then
    echo "::error file=$script::Mac checks failed"
    failed=1
  fi
  echo "::endgroup::"
done
exit "$failed"
