#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the installed proof pipeline with the upstream tests' empty prelude."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def check_import_edit(build, source, output, crates):
    """Replace an imported body after the real verdict and before emission."""
    import proof

    verify = proof.verify
    accepted = image = None
    linked = []
    run = subprocess.run

    def verify_then_edit(compiler, share, graph, work, **kwargs):
        nonlocal accepted, image
        mir = verify(compiler, share, graph, work, **kwargs)
        accepted = (work / "program.mir").read_bytes()
        if not accepted or mir != accepted:
            raise ValueError("the verifier did not return the verdict MIR")
        if build.NATIVE.is_file():
            image = (work / "image.elf").read_bytes()
        replacement = source.parent / "later.txt"
        replacement.write_text("pub fn choice() -> u8 ensures { result ≡ 0 } { 8 }\n")
        replacement.replace(source.parent / "result.rt")
        return mir

    def watch(argv, *args, **kwargs):
        # The image is read when the linker gets it: its folder is gone afterwards.
        if Path(argv[0]).name == "rattle-native":
            linked.append(Path(argv[argv.index("--image") + 1]).read_bytes())
        return run(argv, *args, **kwargs)

    with patch.object(proof, "verify", verify_then_edit), \
            patch.object(subprocess, "run", side_effect=watch) as commands:
        build.compile_graph(source, output, crates, True, fixture=True)
    emitted = []
    for call in commands.call_args_list:
        argv = call.args[0]
        if len(argv) > 1 and argv[1] == "build":
            raise ValueError("the proof path recompiled source")
        if Path(argv[0]).name == "rattle-emit":
            emitted.append(call.kwargs.get("input"))
    # A kit with a linker of its own links the image the verdict wrote; one without feeds the MIR to the emitter.
    if build.NATIVE.is_file():
        if not image or emitted or linked != [image]:
            raise ValueError("the linker did not receive the verdict's image once")
    elif not accepted or emitted != [accepted]:
        raise ValueError("the emitter did not receive the exact verified MIR once")


def run(prefix, work, negative=False, *, edit=False):
    work = work.resolve(strict=True)
    sys.path.insert(0, str(prefix / "share/rattle/host"))
    import build

    # Minimal language fixture from rattle/tests/prover/files/trial.sh.
    (work / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
    body = 8 if negative else 0
    if edit:
        (work / "helper.rt").write_text("pub mod result;\n")
    (work / ("result.rt" if edit else "helper.rt")).write_text(
        f"pub fn choice() -> u8 ensures {{ result ≡ 0 }} {{ {body} }}\n")
    helper = "helper::result" if edit else "helper"
    (work / "app.rt").write_text(
        f"fn main() -> u8 ensures {{ result ≡ 0 }} {{ {helper}::choice() }}\n")
    source = work / "app.crates"
    source.write_text("helper helper.rt\napp app.rt helper\n")
    crates = build.roots(source)
    if [name for name, _, _ in crates] != ["core", "helper", "app"]:
        raise ValueError("unexpected control graph")
    crates[0] = ("core", work / "core.rt", ())
    output = work / "checked"
    if edit:
        check_import_edit(build, source, output, crates)
    else:
        build.compile_graph(source, output, crates, True, fixture=True)
    subprocess.run([output], check=True)


def check(prefix):
    os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0",
                      RATTLE_PROOF_CACHE="off")
    with tempfile.TemporaryDirectory() as tmp:
        run(prefix, Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        run(prefix, Path(tmp), edit=True)
    print("PASS imported body changed from 0 to 8 after verdict, what the verdict accepted was compiled, program returned 0")
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run([sys.executable, "-IB", Path(__file__).resolve(),
                                 prefix, "--negative", tmp], text=True, capture_output=True)
        if (result.returncode != 1 or (Path(tmp) / "checked").exists()
                or "goal returns" not in result.stderr or "result = 8" not in result.stderr):
            raise ValueError("failure did not identify the false contract\n" + result.stderr[-2048:])
    print("PASS 3-crate proof fixture, signed Mac execution and rejected false postcondition")
    print("The fixture uses the empty test prelude. Run a std project separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--negative", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.negative:
        run(args.prefix.resolve(strict=True), args.negative, True)
    else:
        check(args.prefix.resolve(strict=True))
