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
# sources, proved.
TWINS = {
    "baseline": struct(folder = "compiler/backend/codegen/baseline", label = "//compiler/backend/aarch64/baseline:x64_backend", default = True, proof = "//compiler/backend/aarch64/proofs/x64_backend:x64_backend"),
    "quick": struct(folder = "compiler/backend/codegen/quick", label = "//compiler/backend/aarch64/quick:flat", default = True),
    "runtime": struct(folder = "compiler/backend/runtime", label = "//compiler/backend/aarch64/runtime:runtime", default = True),
    "tables": struct(folder = "compiler/backend/abi/tables", label = "//compiler/backend/aarch64/tables:tables", default = True),
    "adapters": struct(folder = "compiler/backend/abi/ffi/adapters", label = "//compiler/backend/aarch64/adapters:adapters", default = True),
    "hosted": struct(folder = "compiler/backend/abi/ffi/hosted", label = "//compiler/backend/aarch64/hosted:hosted", default = True),
    "link": struct(folder = "compiler/backend/link", label = "//compiler/backend/aarch64/link:link", default = True, proof = "//compiler/backend/aarch64/proofs/link:link"),
    # The linker's tests with AArch64's references and layout. Only Bazel builds them.
    "link_tests": struct(folder = "compiler/backend/link/tests", label = "//compiler/backend/aarch64/link/tests:link_tests", default = True, overlay = False),
    "machine": struct(folder = "compiler/backend/machine", label = "//compiler/backend/aarch64/machine:machine_constants", default = True),
    "listings": struct(folder = "compiler/backend/abi/tables/listings", label = "//compiler/backend/aarch64/tables/listings:table_listings", default = True),
    # The virtual chip: x86-64's instructions, each lowered to AArch64's. `baseline` is built on it.
    "assembler": struct(folder = "compiler/backend/x86/assembler", label = "//compiler/backend/aarch64/virtual:assembler", default = True),
    # The assembler's tests with AArch64's bytes. Only Bazel builds them.
    "assembler_tests": struct(folder = "compiler/backend/x86/assembler/tests", label = "//compiler/backend/aarch64/virtual/tests:assembler_tests", default = True, overlay = False),
    # The bottom of the optimizing generator, which o3/README.md says is off until O3 is switched on.
    "o3_asm": struct(folder = "compiler/backend/codegen/optimizing/x86/asm", label = "//compiler/backend/aarch64/o3/asm:x64_asm", default = False),
    "o3_layout": struct(folder = "compiler/backend/codegen/optimizing/x86/layout", label = "//compiler/backend/aarch64/o3/layout:x64_layout", default = False),
    "o3_assemble": struct(folder = "compiler/backend/codegen/optimizing/x86/assemble", label = "//compiler/backend/aarch64/o3/assemble:x64_assemble", default = False),
    "o3_emit": struct(folder = "compiler/backend/codegen/optimizing/emit", label = "//compiler/backend/aarch64/o3/emit:o3_emit", default = False),
    # The crates over the generator whose proofs rest on it, as the proof view has them: the same text over AArch64's
    # generator, proved. Only the proof view uses them.
    "o3_graph": struct(folder = "compiler/backend/codegen/common/graph", label = "//compiler/backend/aarch64/proofs/o3_graph:o3_graph", default = True, overlay = False, setting = "a64_logic"),
    "o3_interface": struct(folder = "compiler/backend/codegen/common/interface", label = "//compiler/backend/aarch64/proofs/o3_interface:o3_interface", default = True, overlay = False, setting = "a64_logic"),
    "x64_refinement": struct(folder = "compiler/backend/codegen/baseline/refinement", label = "//compiler/backend/aarch64/proofs/x64_refinement:x64_refinement", default = True, overlay = False, setting = "a64_logic"),
    "o3_refinement": struct(folder = "compiler/backend/codegen/common/refinement", label = "//compiler/backend/aarch64/proofs/o3_refinement:o3_refinement", default = True, overlay = False, setting = "a64_logic"),
    "o3_tracking": struct(folder = "compiler/backend/codegen/common/tracking", label = "//compiler/backend/aarch64/proofs/o3_tracking:o3_tracking", default = True, overlay = False, setting = "a64_logic"),
    "assembler_theory": struct(folder = "compiler/backend/x86/assembler/theory", label = "//compiler/backend/aarch64/proofs/assembler_theory:assembler_theory", default = True, overlay = False, setting = "a64_logic"),
    "x86_processor": struct(folder = "compiler/backend/refinement/x86", label = "//compiler/backend/aarch64/proofs/a64_x86_processor:x86_processor", default = True, overlay = False, setting = "a64_logic"),
    "linux": struct(folder = "compiler/backend/refinement/linux", label = "//compiler/backend/aarch64/proofs/a64_linux_claim:linux", default = True, overlay = False, setting = "a64_logic"),
    "linking": struct(folder = "compiler/backend/codegen/common/linking", label = "//compiler/backend/aarch64/proofs/x64_linking:x64_linking", default = True, overlay = False, setting = "a64_logic"),
    "runtime_theory": struct(folder = "compiler/backend/runtime/theory", label = "//compiler/backend/aarch64/proofs/a64_runtime_theory:runtime_theory", default = True, overlay = False, setting = "a64_logic"),
    # The wrapper that lowering writes before shared generic code. It is inert until O3 is switched on.
    "o3_wrapper": struct(folder = "compiler/backend/codegen/optimizing/lowering/a64_wrapper", label = "//compiler/backend/aarch64/o3/wrapper:a64_wrapper", default = True),
}

def twin(name):
    """What a crate's `twin` attribute needs: its twin's label, and the setting that says when to use it."""
    return struct(
        label = TWINS[name].label,
        setting = "//compiler/backend/aarch64:use_" + getattr(TWINS[name], "setting", name),
        proof = getattr(TWINS[name], "proof", None),
        proof_setting = "//compiler/backend/aarch64:view_" + name,
    )
