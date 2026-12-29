#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py KIT DIR: translate example.rt's `compute` from MIR, run it and native Rattle's build.

KIT is a Rattle installation for this Mac, DIR a folder that doesn't exist yet.
"""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "arm64-evidence/validate"))
sys.path.insert(0, str(HERE))
import translate
import validate
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

EXPECTED = "result: 400030072\n"


def run(command, cwd, notes=False):
    done = subprocess.run([str(w) for w in command], cwd=cwd, capture_output=True, text=True, timeout=600)
    if done.returncode or (done.stderr and not notes):
        sys.exit(f"FAIL: {Path(command[0]).name} ended with {done.returncode}\n{done.stderr[:2000]}")
    return done.stdout


def llvm(work, ir, label, level):
    (work / f"{label}.ll").write_text(ir)
    run(["/usr/bin/clang", level, "-Wno-override-module", work / f"{label}.ll", HERE / "main.c",
         "-o", work / label], work)
    return run([work / label], work)


def changed(text, function, old, new):
    """`text` with one line of one function's section replaced."""
    start = text.index(f'Name {{ text: "{function}" }}')
    end = text.find("\nfunction ", start) + 1 or len(text)
    section = text[start:end]
    if section.count(old + "\n") < 1:
        sys.exit(f"FAIL: control: {function} has no line {old!r}")
    return text[:start] + section.replace(old + "\n", new + "\n", 1) + text[end:]


def refused(label, text, entry, wanted):
    try:
        translate.translate(text, entry, "rat_compute")
    except translate.Refused as reason:
        if wanted not in str(reason):
            sys.exit(f"FAIL: control, {label}: refused for another reason: {reason}")
        print(f"control refused, {label}: {reason}")
    else:
        sys.exit(f"FAIL: control, {label}: accepted")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    prefix, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    work.mkdir()
    kit = validate.Kit(prefix, work)
    source = work / "example.rt"
    shutil.copyfile(HERE / "example.rt", source)
    words = [w for d in validate.cross.LIBRARY
             for w in ("--interface", f"{d}.interface", "--codegen-interface", f"{d}.rtc")]
    kit.step("mir", "app", "app.mir", source, *words)
    text = validate.quiet([kit.printer, "--layouts", *kit.below, "app.mir"], work)+ "\n"

    for level in ((), ("--quick",)):
        label = "native" + "".join(level)
        run([prefix / "bin/rattle-mac", source, "-o", work / label, *level, *unproved.words(prefix)], work, notes=True)
        said = run([work / label], work)
        if said != EXPECTED:
            sys.exit(f"FAIL: {label} said {said!r}")
        print(f"{label}: {said}", end="")
    ir = translate.translate(text, "app::compute", "rat_compute")
    for level in ("-O0", "-O2"):
        said = llvm(work, ir, f"llvm{level}", level)
        if said != EXPECTED:
            sys.exit(f"FAIL: llvm {level} said {said!r}")
        print(f"llvm {level}: {said}", end="")

    measure = "app::impl-Measure-for-Pair::measure"
    refused("a type left unresolved", text, "app::first", "is unresolved")
    refused("an operation the translator doesn't have",
            changed(text, measure, "0 Return(Copy(1))", "0 Abort(UserAbort)"),
            "app::compute", "unsupported statement Abort")
    refused("a field moved outside its type",
            changed(text, measure, "field Term(0) - 0 0 offset 8", "field Term(0) - 0 0 offset 16"),
            "app::compute", "outside its 16 bytes")
    moved = changed(text, measure, "field Term(0) - 0 0 offset 8", "field Term(0) - 0 0 offset 0")
    said = llvm(work, translate.translate(moved, "app::compute", "rat_compute"), "moved", "-O0")
    if said == EXPECTED:
        sys.exit("FAIL: control, a moved field offset: the same answer")
    print(f"control differs, a moved field offset in measure alone: {said}", end="")
    print("PASS. Nothing here is proved.")


if __name__ == "__main__":
    main()
