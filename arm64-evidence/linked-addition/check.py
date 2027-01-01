#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile add.rt with --prove, read the words of `add` back from the linked, signed program, check the
theorem of proofs/ on them, and run every pair of numbers below 256.

usage: KIT=/path/to/kit python3 -B check.py

KIT is an installed Mac package's folder. Exit 0: the theorem checks, both changed inputs are refused and
the program counts no wrong sum. Nothing is written beside this file.
"""
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MODEL = HERE.parents[1] / "rattle/compiler/backend/aarch64/model/a64/src"
STUBS = HERE.parent / "darwin-stubs"
sys.dont_write_bytecode = True
sys.path.insert(0, str(STUBS))
import checker  # noqa: E402


def compiled(kit, work):
    """The signed program and the ARM64 ELF image that it was linked from.

    The linker is built from this tree's macos/native, which takes an image; a kit's own may not."""
    linker = work / "linker"
    (linker / "bin").mkdir(parents=True)
    shutil.copy2(kit / "bin/rattle-bootstrap", linker / "bin")
    shutil.copytree(kit / "lib", linker / "lib")
    subprocess.run(["sh", HERE.parents[1] / "macos/native/build.sh", linker], check=True)
    sys.path.insert(0, str(kit / "share/rattle/host"))
    import build
    import proof
    from proof_cache import directory
    source = work / "add.rt"
    shutil.copyfile(HERE / "add.rt", source)
    crates = build.roots(source)
    proof.verify(build.COMPILER, build.SHARE, crates, work, projects=proof.project_files(crates),
                 cache=directory(), executable="image.elf", level="baseline", strict=False, notes=[])
    image, program = work / "image.elf", work / "add"
    subprocess.run([linker / "bin/rattle-native", "--image", image, "-o", program], cwd=work, check=True,
                   stdin=subprocess.DEVNULL)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True)
    return program, image


def elf_function(image, wanted):
    """The address and size of the one function `wanted`, and the executable segment's address."""
    data = image.read_bytes()
    phoff, shoff = struct.unpack_from("<QQ", data, 32)
    phsize, phnum, shsize, shnum = struct.unpack_from("<HHHH", data, 54)
    text = [struct.unpack_from("<IIQQ", data, phoff + k * phsize) for k in range(phnum)]
    base = [vaddr for kind, flags, _, vaddr in text if kind == 1 and flags & 1]
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + k * shsize) for k in range(shnum)]
    found = []
    for section in sections:
        if section[1] != 2:
            continue
        strings = sections[section[6]][4]
        for at in range(section[4], section[4] + section[5], 24):
            name, info, _, _, value, size = struct.unpack_from("<IBBHQQ", data, at)
            text_name = data[strings + name:data.index(b"\0", strings + name)].decode()
            if info & 15 == 2 and re.search(wanted, text_name):
                found.append((text_name, value, size))
    if len(found) != 1 or len(base) != 1:
        raise SystemExit(f"check: no single function to read: {[n for n, _, _ in found]}")
    return found[0], base[0]


def linked_words(program):
    """The words of the program's __RTEXT,__text, and the address of the first."""
    data = program.read_bytes()
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19 and data[at + 8:at + 24].rstrip(b"\0") == b"__RTEXT":
            address, length, offset = struct.unpack_from("<QQI", data, at + 72 + 32)
            return address, list(struct.unpack_from(f"<{length // 4}I", data, offset))
        at += size
    raise SystemExit("check: the program has no __RTEXT")


def function_words(program, image):
    (name, value, size), base = elf_function(image, ADD)
    start, words = linked_words(program)
    first = (value - base) // 4
    found = words[first:first + size // 4]
    address = start + 4 * first
    # The program's own call: a `bl` somewhere in it must go to this address.
    calls = [k for k, w in enumerate(words) if w >> 26 == 0x25
             and start + 4 * (k + (w & 0x3ffffff) - ((w >> 25 & 1) << 26)) == address]
    if not calls:
        raise SystemExit("check: no call of the program goes to the words read")
    print(f"check: {name}: {len(found)} words at {address:#x}, {len(calls)} call(s) to them")
    return found


def stage(work, words, bound):
    """The model and this folder's two crates as the checker reads them."""
    def renamed(text):
        for library, crate in (("A64", "a64"), ("Linked", "linked")):
            text = re.sub(rf"(^|[^A-Za-z0-9_.]){library}\.", rf"\1Rattle.{crate}.specs.", text, flags=re.M)
        return text.replace("Rattle.a64_assembler.types", "Rattle.a64_assembler.specs.types")

    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(renamed(text), encoding="utf-8")

    model = work / "a64"
    names = ["Base", "State", "Registers", "Conditions", "Insn", "Step"]
    for path in [MODEL / f"{n}.antt" for n in names] + sorted((MODEL / "Insn").glob("*.antt")):
        write(model / path.relative_to(MODEL), path.read_text(encoding="utf-8"))
    write(model / "Proofs/Frame.antt", (MODEL / "Proofs/Frame.antt").read_text(encoding="utf-8"))
    write(model / "Proofs.antt", "pub mod Frame\n")
    write(model / "Lib.antt", "".join(f"pub mod {n}\n" for n in [*names, "Proofs"]))
    linked = work / "linked"
    listed = ", ".join(f"0x{w:08X}" for w in words)
    write(linked / "specs/Words.antt",
          "from Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌\n\n"
          f"abbrev pub words : List ℕ\nwords = [ {listed} ]\n")
    stated = (HERE / "specs/Bound.antt").read_text(encoding="utf-8")
    write(linked / "specs/Bound.antt", stated.replace("bound = 112", f"bound = {bound}"))
    write(linked / "specs/Lib.antt", "pub mod Bound\npub mod Words\n")
    write(linked / "proofs/Theorem.antt", (HERE / "proofs/Theorem.antt").read_text(encoding="utf-8"))
    write(linked / "proofs/Lib.antt", "pub mod Theorem\n")
    return model, linked


def verdict(kit, work, words, bound=112):
    """True if the theorem checks on these words and this bound."""
    subprocess.run(["bash", str(STUBS / "mount.sh"), str(work)], check=True)
    assembler = work / "a64_assembler"
    (assembler / "Lib.antt").write_text(
        "".join(f"pub mod {p.stem}\n" for p in sorted(assembler.glob("*.antt"))))
    model, linked = stage(work, words, bound)
    (work / "core").mkdir()
    (work / "core/lib.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
    (work / "core/Lib.antt").write_text("")
    (work / "empty.rt").write_text("")
    out = work / "out"
    out.mkdir()
    try:
        checker.checked(kit, [("core", work / "core/lib.rt", work / "core", None),
                              ("a64_assembler", work / "empty.rt", assembler, None),
                              ("a64", work / "empty.rt", model, None),
                              ("linked", work / "empty.rt", linked / "specs", linked / "proofs")], out)
    except subprocess.CalledProcessError:
        return False
    return True


def main():
    if "KIT" not in os.environ:
        sys.exit(__doc__)
    kit = Path(os.environ["KIT"]).resolve(strict=True)
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch).resolve()
        for name in ("build", "theorem", "word", "bound"):
            (scratch / name).mkdir()
        program, image = compiled(kit, scratch / "build")
        words = function_words(program, image)
        if not verdict(kit, scratch / "theorem", words):
            sys.exit("check: REFUSED: the theorem doesn't check on these words")
        # `adds x9, x9, x16` made to write x8 instead.
        changed = [w - 1 if w == 0xAB100129 else w for w in words]
        if changed == words or verdict(kit, scratch / "word", changed):
            sys.exit("check: the control with one changed word was not refused")
        if verdict(kit, scratch / "bound", words, 96):
            sys.exit("check: the control with a bound of 96 bytes was not refused")
        ran = subprocess.run([program], capture_output=True, text=True, timeout=60)
        if ran.returncode or ran.stdout != "0\n":
            sys.exit(f"check: the run gave status {ran.returncode} and {ran.stdout!r}")
    print(f"check: PASS on macOS {platform.mac_ver()[0]}: theorem checked, changed word and bound of 96 "
          "refused, 65,536 pairs with no wrong sum")


ADD = r"^app::add$"

if __name__ == "__main__":
    main()
