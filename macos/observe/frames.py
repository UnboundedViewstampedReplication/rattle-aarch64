# SPDX-License-Identifier: Apache-2.0
"""Whether two locals get the same place in a frame, for each generator.

frames.rt has three arrays of 512 bytes in one function: one after another in blocks (`apart`),
all alive to the end (`together`), one after another without blocks (`unscoped`), and with the
address of the first kept while the others start (`kept`). The compiler has no switch for reuse,
so `together` is what a frame is without it. The check links each build with rattle-native of this
checkout, reads each frame's size from the function's own words in the Mac file, and runs the
program, which compares the sums it gets through every array.
"""

import sys

import common
import futures
import statics

SOURCE = common.ROOT / "macos/observe/frames.rt"
LEVELS = {"baseline": ["--baseline"], "Quick": [], "O3": ["-O3", "--whole-program"]}
FUNCTIONS = ("apart", "together", "unscoped", "kept")
ARRAY = 512
# Bytes of each frame as measured, below the saved registers that the first instruction stores.
MEASURED = {
    "baseline": {"apart": 768, "together": 1792, "unscoped": 1792, "kept": 1280},
    "Quick": {"apart": 528, "together": 1536, "unscoped": 1552, "kept": 1040},
    "O3": {"apart": 544, "together": 1552, "unscoped": 1568, "kept": 1056},
}


def frame(code, name):
    """What the prologue subtracts: from x29 into x9 (baseline), or from sp."""
    start, size = code.functions[f"app::{name}"]
    for word in code.read[(start - code.low) // 4:(start - code.low + size) // 4]:
        if word & 0xFF800000 == 0xD1000000 and (word & 31, word >> 5 & 31) in ((9, 29), (31, 31)):
            return (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
    raise common.Failed(f"{name}: no subtraction that makes a frame")


def judged(level, sizes, expected):
    common.need(sizes == expected, f"{level}: frames {sizes}, expected {expected}")
    together = sizes["together"]
    common.need(together >= 3 * ARRAY, f"{level}: three live arrays in {together} bytes")
    common.need(2 * ARRAY <= sizes["kept"] < 3 * ARRAY, f"{level}: with one array kept, {sizes['kept']} bytes")


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        linker = statics.native(prefix, folder)
        (folder / "frames.rt").write_bytes(SOURCE.read_bytes())
        (folder / "app.crates").write_text("app frames.rt std\n")
        for level, flags in LEVELS.items():
            elf, program = folder / f"{level}.elf", folder / level
            common.run(sys.executable, "-IB", "-c", futures.COMPILE, prefix,
                       (folder / "app.crates").resolve(), elf, *flags)
            common.run(linker, "--image", elf, "-o", program)
            code = futures.Code(elf, program)
            code.words()
            sizes = {name: frame(code, name) for name in FUNCTIONS}
            common.run(program)
            judged(level, sizes, MEASURED[level])
            shares = [n for n in ("apart", "unscoped", "kept") if sizes[n] < sizes["together"]]
            print(f"{level}: " + ", ".join(f"{n} {sizes[n]}" for n in FUNCTIONS)
                  + f" bytes; places are shared in {', '.join(shares) or 'none'}; all sums right")
        wrong = dict(MEASURED[level], apart=MEASURED[level]["apart"] + 16)
        try:
            judged(level, sizes, wrong)
        except common.Failed as failure:
            print(f"control an expected size off by 16: {failure}")
        else:
            raise common.Failed("an expected size off by 16 was accepted")
