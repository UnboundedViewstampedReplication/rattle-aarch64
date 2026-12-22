# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The logic's libraries that have a copy for AArch64, where user space has 48 bits and not 47."""

_COPIES = {
    "//compiler/backend/abi/tables/cache": "//compiler/backend/aarch64/proofs/abi/tables/cache",
    "//compiler/backend/abi/tables/model": "//compiler/backend/aarch64/proofs/abi/tables/model",
    "//compiler/backend/abi/tables/runtime": "//compiler/backend/aarch64/proofs/abi/tables/runtime",
    "//compiler/backend/refinement/function": "//compiler/backend/aarch64/proofs/refinement/function",
    "//compiler/backend/refinement/function/tests": "//compiler/backend/aarch64/proofs/refinement/function/tests",
    "//compiler/backend/refinement/threads": "//compiler/backend/aarch64/proofs/refinement/threads",
}

# AArch64's table assembly has its own name, which its twin's crates import, so it goes beside x86-64's and not in place
# of it.
_BESIDE = {"//compiler/backend/abi/tables/assembly": ("//compiler/backend/aarch64/tables/assembly", "RattleAarch64TableAssembly")}

def for_machine(libraries):
    """Returns a `rattle_logic`'s libraries, with AArch64's copies in them under `--define=a64_logic=on`."""
    copied = {}
    for label, name in libraries.items():
        copied[_COPIES.get(label, label)] = name
        if label in _BESIDE:
            copied[_BESIDE[label][0]] = _BESIDE[label][1]
    return select({
        "//compiler/backend/aarch64:use_a64_logic": copied,
        "//conditions:default": libraries,
    })

def proofs_for_machine(files, copied):
    """Returns a crate's `specs` or `proofs`: `copied` under `--define=a64_logic=on` on AArch64 and else its own `files`.

    bootstrap.sh reads a BUILD file's text and takes every line that starts with a label for a dependency, so the
    `select` is here and not there."""
    return select({
        "//compiler/backend/aarch64:use_a64_logic": copied,
        "//conditions:default": files,
    })
