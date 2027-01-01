"""Call native Rattle exports from C, and C from Rattle, with the whole AArch64 convention.

    python3 -B linux-arm64/c-abi/check.py --rattle RATTLE [--library DIR] [--container NAME]

The reference is the same C program with every function written in C. No proof is checked.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common

HERE = Path(__file__).resolve().parent
C = ("abi.h", "main.c", "callee.c", "twin.c", "preserved.S")


def program(kit, source, level, folder):
    """main.c over the Rattle library `source`."""
    out, step, objects = kit.objects(source, level, "shapes", folder=folder)
    for name in C:
        (out / name).write_bytes((HERE / name).read_bytes())
    kit.c_compile(["-O2", "-pthread", "main.c", "callee.c", "preserved.S", "imports.o", "-o", "image"],
                  out, out / "image")
    step("link", "--unproved", "--crate-name", "shapes", "--output", "app", "--image", "image", *objects)
    kit.send()
    return out


def output(kit, out, path):
    code, got, err = kit.command([path], cwd=out, env={}, timeout=60)
    if code:
        common.fail(f"{path} ended with {code}\n{(got + err)[:1000]}")
    return got


def main():
    kit = common.Kit(__doc__, cross=True)
    reference = kit.work / "reference"
    reference.mkdir()
    for name in C:
        (reference / name).write_bytes((HERE / name).read_bytes())
    kit.c_compile(["-O2", "main.c", "callee.c", "twin.c", "preserved.S", "-o", "reference"],
                  reference, reference / "reference")
    wanted = output(kit, reference, "./reference")
    if "registers changed 0\n" not in wanted or "changes 2\n" not in wanted:
        common.fail(f"the reference's register checks don't hold\n{wanted[-200:]}")

    for level in common.LEVELS:
        out = program(kit, HERE / "shapes.rt", level, level)
        bad = common.differences(wanted, output(kit, out, "./app"))
        if bad:
            common.fail(f"{level}: {bad}")
        print(f"{level}: {len(wanted.splitlines())} lines equal the C reference")

    # Control: one argument taken for its neighbour changes one line.
    source = (HERE / "shapes.rt").read_text()
    planted = source.replace("8, h.a)).wrapping_add(weigh(9, h.b))", "8, h.b)).wrapping_add(weigh(9, h.a))")
    if planted == source:
        common.fail("nothing to plant in")
    (kit.work / "planted.rt").write_text(planted)
    out = program(kit, kit.work / "planted.rt", "dev", "planted")
    bad = common.differences(wanted, output(kit, out, "./app"))
    if not bad:
        common.fail("swapped struct fields weren't noticed")
    print(f"control: swapped struct fields, {bad[:80]}")
    print("PASS")


if __name__ == "__main__":
    main()
