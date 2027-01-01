# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The crates that a Bazel build on AArch64 replaces with their twins. BAZEL.md has the design.

`overlay`, beside this file, lists the same crates for bootstrap.sh. `twins_test` fails if the two differ.
"""

# Each twinned crate by a name for it here: its x86-64 folder, as `overlay` has it, the label of its twin, and
# whether a build uses the twin unless told not to. A twin that is off here has its line in `overlay` commented.
# A twin that has `overlay = False` is for proofs: bootstrap.sh builds from the x86-64 crate's own source, so
# `overlay` doesn't list it, and `twins_test` leaves it out. One that has a `setting` has no switch of its own, and is
# used where `use_` and that setting hold.
# One that has a `proof` label is stood for by that crate in the AArch64 proof view (`--define=a64_logic=on`): the same
# sources, proved. `is_open` says that the proof
# isn't there yet, or rests on one that isn't: nothing over it can be proved, `_PROVED` leaves it out, and `twins_test`
# fails when a test that counts stands on it.
TWINS = {
    "baseline": struct(folder = "compiler/backend/codegen/baseline", label = "//compiler/backend/aarch64/baseline:x64_backend", default = True, proof = "//compiler/backend/aarch64/proofs/x64_backend:x64_backend"),
    "quick": struct(folder = "compiler/backend/codegen/quick", label = "//compiler/backend/aarch64/quick:flat", default = True, proof = "//compiler/backend/aarch64/proofs/flat:flat"),
    "runtime": struct(folder = "compiler/backend/runtime", label = "//compiler/backend/aarch64/runtime:runtime", default = True),
    "tables": struct(folder = "compiler/backend/abi/tables", label = "//compiler/backend/aarch64/tables:tables", default = True),
    "adapters": struct(folder = "compiler/backend/abi/ffi/adapters", label = "//compiler/backend/aarch64/adapters:adapters", default = True),
    "hosted": struct(folder = "compiler/backend/abi/ffi/hosted", label = "//compiler/backend/aarch64/hosted:hosted", default = True),
    "mac_adapters": struct(folder = "compiler/backend/abi/mac_adapters", label = "//compiler/backend/aarch64/mac_adapters:mac_adapters", default = True, setting = "adapters"),
    "relocatable": struct(folder = "compiler/backend/abi/relocatable", label = "//compiler/backend/aarch64/relocatable:relocatable_object", default = True, setting = "hosted"),
    "link": struct(folder = "compiler/backend/link", label = "//compiler/backend/aarch64/link:link", default = True, proof = "//compiler/backend/aarch64/proofs/link:link"),
    # The linker's tests with AArch64's references and layout. Only Bazel builds them.
    "link_tests": struct(folder = "compiler/backend/link/tests", label = "//compiler/backend/aarch64/link/tests:link_tests", default = True, overlay = False),
    "machine": struct(folder = "compiler/backend/machine", label = "//compiler/backend/aarch64/machine:machine_constants", default = True),
    "listings": struct(folder = "compiler/backend/abi/tables/listings", label = "//compiler/backend/aarch64/tables/listings:table_listings", default = True),
    # The virtual chip: x86-64's instructions, each lowered to AArch64's. `baseline` is built on it.
    "assembler": struct(folder = "compiler/backend/x86/assembler", label = "//compiler/backend/aarch64/virtual:assembler", default = True),
    # The assembler's tests with AArch64's bytes. Only Bazel builds them.
    "assembler_tests": struct(folder = "compiler/backend/x86/assembler/tests", label = "//compiler/backend/aarch64/virtual/tests:assembler_tests", default = True, overlay = False),
    # The compiler without its prover, which refuses a program that the theorem doesn't cover. Only Bazel builds it.
    "verified": struct(folder = "compiler/cli/verified", label = "//compiler/backend/aarch64/verified:verified", default = True, overlay = False),
    "frame_items": struct(folder = "tools/frames/items", label = "//tools/frames/aarch64:frame_items", default = True),
    # The bottom of the optimizing generator.
    "o3_asm": struct(folder = "compiler/backend/codegen/optimizing/x86/asm", label = "//compiler/backend/aarch64/o3/asm:x64_asm", default = True),
    "o3_layout": struct(folder = "compiler/backend/codegen/optimizing/x86/layout", label = "//compiler/backend/aarch64/o3/layout:x64_layout", default = True, proof = "//compiler/backend/aarch64/proofs/o3_layout:x64_layout"),
    "o3_assemble": struct(folder = "compiler/backend/codegen/optimizing/x86/assemble", label = "//compiler/backend/aarch64/o3/assemble:x64_assemble", default = True, proof = "//compiler/backend/aarch64/proofs/o3_assemble:x64_assemble"),
    "o3_emit": struct(folder = "compiler/backend/codegen/optimizing/emit", label = "//compiler/backend/aarch64/o3/emit:o3_emit", default = True, proof = "//compiler/backend/aarch64/proofs/o3_emit:o3_emit"),
    # The crates over the generator whose proofs rest on it, as the proof view has them: the same text over AArch64's
    # generator, proved. Only the proof view uses them.
    "codegen": struct(folder = "compiler/backend/codegen", label = "//compiler/backend/aarch64/proofs/codegen:codegen", default = True, overlay = False, setting = "a64_logic"),
    "o3_graph": struct(folder = "compiler/backend/codegen/common/graph", label = "//compiler/backend/aarch64/proofs/o3_graph:o3_graph", default = True, overlay = False, setting = "a64_logic"),
    "o3_interface": struct(folder = "compiler/backend/codegen/common/interface", label = "//compiler/backend/aarch64/proofs/o3_interface:o3_interface", default = True, overlay = False, setting = "a64_logic"),
    "x64_refinement": struct(folder = "compiler/backend/codegen/baseline/refinement", label = "//compiler/backend/aarch64/proofs/x64_refinement:x64_refinement", default = True, overlay = False, setting = "a64_logic"),
    "o3_refinement": struct(folder = "compiler/backend/codegen/common/refinement", label = "//compiler/backend/aarch64/proofs/o3_refinement:o3_refinement", default = True, overlay = False, setting = "a64_logic"),
    "o3_tracking": struct(folder = "compiler/backend/codegen/common/tracking", label = "//compiler/backend/aarch64/proofs/o3_tracking:o3_tracking", default = True, overlay = False, setting = "a64_logic"),
    "o3_rules": struct(folder = "compiler/backend/codegen/common/rules", label = "//compiler/backend/aarch64/proofs/o3_rules:o3_rules", default = True, overlay = False, setting = "a64_logic"),
    "assembler_theory": struct(folder = "compiler/backend/x86/assembler/theory", label = "//compiler/backend/aarch64/proofs/assembler_theory:assembler_theory", default = True, overlay = False, setting = "a64_logic"),
    "x86_processor": struct(folder = "compiler/backend/refinement/x86", label = "//compiler/backend/aarch64/proofs/a64_x86_processor:x86_processor", default = True, overlay = False, setting = "a64_logic"),
    "plain": struct(folder = "compiler/backend/codegen/plain", label = "//compiler/backend/aarch64/plain:plain", default = True),
    "reached": struct(folder = "compiler/backend/codegen/reached", label = "//compiler/backend/aarch64/reached:reached", default = True),
    "build": struct(folder = "compiler/backend/build", label = "//compiler/backend/aarch64/build:backend", default = True, proof = "//compiler/backend/aarch64/proofs/build:backend"),
    "beside": struct(folder = "compiler/backend/build/beside", label = "//compiler/backend/aarch64/proofs/beside:beside", default = True, overlay = False, setting = "a64_logic"),
    "assembled": struct(folder = "compiler/backend/build/assembled", label = "//compiler/backend/aarch64/proofs/assembled:assembled", default = True, overlay = False, setting = "a64_logic"),
    "inlined": struct(folder = "compiler/backend/passes/common/executable", label = "//compiler/backend/aarch64/proofs/inlined:inlined", default = True, overlay = False, setting = "a64_logic"),
    "pruned": struct(folder = "compiler/backend/passes/prune/executable", label = "//compiler/backend/aarch64/proofs/pruned:pruned", default = True, overlay = False, setting = "a64_logic"),
    "folded": struct(folder = "compiler/backend/passes/statics/executable", label = "//compiler/backend/aarch64/proofs/folded:folded", default = True, overlay = False, setting = "a64_logic"),
    "recurred": struct(folder = "compiler/backend/passes/recursion/executable", label = "//compiler/backend/aarch64/proofs/recurred:recurred", default = True, overlay = False, setting = "a64_logic"),
    "one_thread": struct(folder = "compiler/backend/passes/atomics/executable", label = "//compiler/backend/aarch64/proofs/one_thread:one_thread", default = True, overlay = False, setting = "a64_logic"),
    "rewrite_theory": struct(folder = "compiler/backend/build/theory", label = "//compiler/backend/aarch64/proofs/rewrite_theory:rewrite_theory", default = True, overlay = False, setting = "a64_logic"),
    "rewrite_tests": struct(folder = "compiler/backend/build/theory/tests", label = "//compiler/backend/aarch64/proofs/rewrite_tests:rewrite_tests", default = True, overlay = False, setting = "a64_logic"),
    "specialized": struct(folder = "compiler/backend/passes/quick-specialize/executable", label = "//compiler/backend/aarch64/proofs/specialized:specialized", default = True, overlay = False, setting = "a64_logic"),
    "linux": struct(folder = "compiler/backend/refinement/linux", label = "//compiler/backend/aarch64/proofs/a64_linux_claim:linux", default = True, overlay = False, setting = "a64_logic"),
    "linking": struct(folder = "compiler/backend/codegen/common/linking", label = "//compiler/backend/aarch64/proofs/x64_linking:x64_linking", default = True, overlay = False, setting = "a64_logic"),
    "runtime_theory": struct(folder = "compiler/backend/runtime/theory", label = "//compiler/backend/aarch64/proofs/a64_runtime_theory:runtime_theory", default = True, overlay = False, setting = "a64_logic"),
    "x64": struct(folder = "compiler/backend/x86/inst", label = "//compiler/backend/aarch64/proofs/x64:x64", default = True, overlay = False, setting = "a64_logic"),
    "mid": struct(folder = "compiler/backend/codegen/optimizing/ir/mid", label = "//compiler/backend/aarch64/proofs/o3_mid:mid", default = True, overlay = False, setting = "a64_logic"),
    # O3 itself, whose join of the wrapper and the body asks for whole words.
    "o3": struct(folder = "compiler/backend/codegen/optimizing", label = "//compiler/backend/aarch64/proofs/codegen/optimizing:o3", default = True, overlay = False, setting = "a64_logic"),
    # Lowering, whose wrapper for shared generic code is AArch64's own.
    "to_mid": struct(folder = "compiler/backend/codegen/optimizing/lowering", label = "//compiler/backend/aarch64/o3/lowering:to_mid", default = True, proof = "//compiler/backend/aarch64/proofs/codegen/optimizing/lowering:to_mid"),
    "lanes_theory": struct(folder = "compiler/backend/codegen/optimizing/theory/lanes", label = "//compiler/backend/aarch64/proofs/lanes_theory:lanes_theory", default = True, overlay = False, setting = "a64_logic"),
    "x64_theory": struct(folder = "compiler/backend/x86/theory/laws", label = "//compiler/backend/aarch64/proofs/x64_theory:x64_theory", default = True, overlay = False, setting = "a64_logic"),
    "x64_select_theory": struct(folder = "compiler/backend/codegen/optimizing/x86/theory/select", label = "//compiler/backend/aarch64/proofs/x64_select_theory:x64_select_theory", default = True, overlay = False, setting = "a64_logic"),
    "x64_layout_theory": struct(folder = "compiler/backend/codegen/optimizing/x86/theory/layout", label = "//compiler/backend/aarch64/proofs/codegen/optimizing/x86/theory/layout:x64_layout_theory", default = True, overlay = False, setting = "a64_logic"),
    # What O3's proofs are stated over, under the x86-64 labels, so that everything above has one of each.
    "o3_assemble_theory": struct(folder = "compiler/backend/codegen/optimizing/x86/theory/assemble", label = "//compiler/backend/aarch64/o3/theory/assemble:x64_assemble_theory", default = True, overlay = False, setting = "a64_logic"),
    "o3_bytes": struct(folder = "compiler/backend/codegen/optimizing/emission/bytes", label = "//compiler/backend/aarch64/proofs/o3_bytes:o3_bytes", default = True, overlay = False, setting = "a64_logic"),
    "o3_emission": struct(folder = "compiler/backend/codegen/optimizing/emission/theory", label = "//compiler/backend/aarch64/proofs/codegen/optimizing/emission/theory:o3_emission", default = True, overlay = False, setting = "a64_logic"),
    "flat_stages": struct(folder = "compiler/backend/codegen/quick/stages", label = "//compiler/backend/aarch64/proofs/flat_stages:flat_stages", default = True, overlay = False, setting = "a64_logic"),
    "flat_rules": struct(folder = "compiler/backend/codegen/quick/rules", label = "//compiler/backend/aarch64/proofs/codegen/quick/rules:flat_rules", default = True, overlay = False, setting = "a64_logic"),
    "flat_ir": struct(folder = "compiler/backend/codegen/quick/ir", label = "//compiler/backend/aarch64/proofs/flat_ir:flat_ir", default = True, overlay = False, setting = "a64_logic"),
    "flat_machine": struct(folder = "compiler/backend/codegen/quick/machine", label = "//compiler/backend/aarch64/proofs/flat_machine:flat_machine", default = True, overlay = False, setting = "a64_logic"),
    "flat_emission": struct(folder = "compiler/backend/codegen/quick/emission", label = "//compiler/backend/aarch64/proofs/codegen/quick/emission:flat_emission", default = True, overlay = False, setting = "a64_logic"),
    "o3_given": struct(folder = "compiler/backend/codegen/optimizing/emission/given", label = "//compiler/backend/aarch64/proofs/codegen/optimizing/emission/given:o3_given", default = True, overlay = False, setting = "a64_logic"),
}

def twin(name):
    """What a crate's `twin` attribute needs: its twin's label, and the setting that says when to use it."""
    return struct(
        label = TWINS[name].label,
        setting = "//compiler/backend/aarch64:use_" + getattr(TWINS[name], "setting", name),
        proof = getattr(TWINS[name], "proof", None),
        proof_setting = "//compiler/backend/aarch64:view_" + name,
    )
