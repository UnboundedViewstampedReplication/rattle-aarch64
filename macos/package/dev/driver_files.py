# SPDX-License-Identifier: Apache-2.0
"""Source paths and their destinations under share/rattle/host."""
import shutil

DRIVER = ("build.py", "proof.py", "proof_cache.py", "proof_inputs.py", "elf.py", "install_proofs.py", "Lib.antt")
# The proof cache fingerprints host/*.py. Running tests adds no input to a proof.
SOURCES = {
    **{f"macos/package/dev/host/{name}": name for name in DRIVER},
    "community/maraca/starter.py": "tests/starter.py",
    "macos/package/dev/host/check_and_test.py": "tests/report.py",
    "macos/package/dev/host/test_runner.py": "tests/test_runner.py",
    "macos/package/dev/host/workspace.py": "tests/workspace.py",
    "rattle/bazel/harness/plain.rt": "tests/plain.rt",
    "rattle/bazel/harness/protocol.rt": "tests/protocol.rt",
    "rattle/bazel/harness/with_io.rt": "tests/with_io.rt",
}


def stage(repo, folder):
    for source, name in SOURCES.items():
        target = folder / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(repo / source, target)
