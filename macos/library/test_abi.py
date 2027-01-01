#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Call the exports of a Mac library from C with the functions of `linux-arm64/c-abi`, and compare with
the same C program that has every function written in C. Takes the compiler as `build.py` does:

  python3 macos/library/test_abi.py --image MY_IMAGE

A library's exports call no foreign code, so only the calls from C are here, and the function that keeps
values live across calls calls a Rattle function that isn't inlined. No proof is checked.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHARED = HERE.parents[1] / "linux-arm64/c-abi"
CLANG = ["/usr/bin/xcrun", "clang", "-O2", "-Wall"]


def rattle(source):
    """`shapes.rt` without what calls C."""
    start = source.index('unsafe extern "C" {')
    source = source[:start] + source[source.index("\n}\n", start) + 3:]
    source = re.sub(r"#\[unsafe\(no_mangle\)\]\npub extern \"C\" fn back_\w+\([^)]*\)[^{]*\{[^{}]*(?:&\[\])?[^{}]*\}\n", "",
                    source)
    step = "#[inline(never)]\nfn c_step(x: u64) -> u64 { x.wrapping_mul(3).wrapping_add(1) }\n\n"
    heap = "use std::alloc::Heap;\n\n#[global_allocator]\nstatic HEAP: Heap = Heap;\n\n"
    at = source.index("#[repr(C)]")
    source = source[:at] + heap + step + source[at:]
    if re.search(r"fn back_|extern \"C\" \{", source):
        sys.exit("FAIL shapes.rt has changed: something still calls C")
    return source


def host(main_c):
    """main.c without the calls through `back_`."""
    text = main_c.replace("print(r_##call); print(back_##call);", "print(r_##call);")
    text = text.replace("    WORD(back_empty(79));\n    putchar('\\n');\n", "")
    if "back_empty" in text:
        sys.exit("FAIL main.c has changed")
    return text


def preserved(assembly):
    """The same instructions, with Mach-O's names and without ELF's directives."""
    kept = [line for line in assembly.splitlines() if not re.match(r"\s*\.(type|size|section)\b", line)]
    return re.sub(r"^(\.global\s+|\s+\.global\s+)?(preserved|clobbers)\b", r"\1_\2", "\n".join(kept) + "\n", flags=re.M)


def run(command, **options):
    return subprocess.run([str(word) for word in command], capture_output=True, text=True, timeout=600, **options)


def must(command, **options):
    done = run(command, **options)
    if done.returncode:
        sys.exit(f"FAIL {command[0]}: status {done.returncode}\n{done.stdout}{done.stderr}")
    return done.stdout


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        for name in ("abi.h", "callee.c", "twin.c"):
            (work / name).write_bytes((SHARED / name).read_bytes())
        (work / "main.c").write_text(host((SHARED / "main.c").read_text()))
        (work / "preserved.s").write_text(preserved((SHARED / "preserved.S").read_text()))
        must([*CLANG, "main.c", "callee.c", "twin.c", "preserved.s", "-o", "reference"], cwd=work)
        wanted = must([work / "reference"])
        if "registers changed 0\n" not in wanted or "changes 2\n" not in wanted:
            sys.exit(f"FAIL the reference's register checks don't hold\n{wanted[-200:]}")

        source = rattle((SHARED / "shapes.rt").read_text())
        planted = source.replace("8, h.a)).wrapping_add(weigh(9, h.b))", "8, h.b)).wrapping_add(weigh(9, h.a))")
        if planted == source:
            sys.exit("FAIL nothing to plant in")
        for name, text in (("shapes", source), ("planted", planted)):
            crate = work / name
            crate.mkdir()
            (crate / "shapes.rt").write_text(text)
            (crate / "shapes.crates").write_text("shapes shapes.rt std\n")
            out = work / f"{name}-out"
            built = run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], crate / "shapes.crates",
                         "--name", "shapes", "-o", out])
            if built.returncode:
                sys.exit(f"FAIL build: {built.stdout}{built.stderr}")
            flags = (out / "link-flags").read_text().split()
            must([*CLANG, "main.c", "callee.c", "preserved.s", out / "libshapes.a", *flags, "-o", f"{name}-host"],
                 cwd=work)
            got = must([work / f"{name}-host"])
            same = got == wanted
            if name == "shapes":
                if not same:
                    sys.exit(f"FAIL the output differs\n{got}\n{wanted}")
                print(f"PASS {len(wanted.splitlines())} lines equal the C reference")
            elif same:
                sys.exit("FAIL swapped struct fields weren't noticed")
            else:
                bad = next(a for a, b in zip(got.splitlines(), wanted.splitlines()) if a != b)
                print(f"PASS control: swapped struct fields, {bad[:80]}")


if __name__ == "__main__":
    main()
