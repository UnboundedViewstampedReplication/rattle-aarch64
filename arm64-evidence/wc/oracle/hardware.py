#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the 26 fixed instructions in an ordinary signed arm64 Mach-O."""
from pathlib import Path
import argparse
import platform
import subprocess
import tempfile

OPS = dict(movz="movz x0, #0x1234, lsl #16", movk="movk x0, #0xabcd, lsl #32",
           addi="add x0, x1, #37", subi="sub x0, x1, #37",
           **{op: f"{op} x0, x1, x2" for op in "add sub subs mul and orr eor".split()},
           ldr="ldr x0, [x4, #8]", str="str x0, [x4, #8]",
           ldrb="ldrb w0, [x4, #3]", strb="strb w0, [x4, #3]",
           stp="stp x0, x1, [x4, #16]", ldp="ldp x0, x1, [x4, #16]",
           adrp="adrp x0, #12288", b="b TARGET", beq="b.eq TARGET",
           cbz="cbz x1, TARGET", cbnz="cbnz x1, TARGET", bl="bl TARGET",
           blr="blr x5", ret="ret", nop="nop")
MASK = (1 << 64) - 1
CASES = [(op, 0x0123456789abcdef, 0x03050709111a1b1c, 5) for op in OPS] + [
    ("beq", 0, 0, 10), ("cbz", 0, MASK, 0), ("cbnz", 0, MASK, 15),
    ("subs", 1 << 63, 1, 0), ("subs", 5, 5, 1), ("subs", 9, 2, 1),
    ("add", MASK, 1, 8), ("mul", MASK, MASK, 10)]


def stub(op, instruction):
    # The target is 12 bytes beyond the tested instruction. Capture the
    # actual successor in X11 without modifying NZCV or any tested register.
    return f"""
.p2align 2
.globl _test_{op}
.globl _word_{op}
_test_{op}:
    mov x9, x0
    mov x10, x30
    ldp x0, x1, [x9, #8]
    ldp x2, x3, [x9, #24]
    add x4, x9, #176
    adr x5, Ltarget_{op}
    mov x30, x5
    adr x11, _word_{op}
    str x11, [x9]
    stp x4, x5, [x9, #40]
    str x30, [x9, #56]
    ldr x11, [x9, #64]
    lsl x11, x11, #28
    msr nzcv, x11
_word_{op}:
    {instruction.replace("TARGET", "Ltarget_" + op)}
Lnext_{op}:
    adr x11, Lnext_{op}
    b Lsave_{op}
Ltarget_{op}:
    adr x11, Ltarget_{op}
Lsave_{op}:
    mrs x12, nzcv
    lsr x12, x12, #28
    str x11, [x9, #104]
    stp x0, x1, [x9, #112]
    stp x2, x3, [x9, #128]
    stp x4, x5, [x9, #144]
    stp x30, x12, [x9, #160]
    mov x30, x10
    ret
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encoder", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("arm64 macOS required")
    encoded = [row.split() for row in args.encoder.read_text().splitlines()]
    if [name for name, _ in encoded] != list(OPS):
        raise SystemExit("unexpected encoder rows")
    words = {name: int(word, 16) for name, word in encoded}
    args.directory.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        assembly, source, exe = work / "test.s", work / "test.c", work / "probe"
        assembly.write_text(".text\n" + "".join(stub(k, v) for k, v in OPS.items()))
        c = Path(__file__).with_name("driver.c").read_text()
        decl = [f"extern void test_{op}(struct pair *); extern const uint32_t word_{op};" for op in OPS]
        runs = [f'check("{op}", &word_{op}, 0x{words[op]:08x}u);' for op in OPS]
        runs += [f'probe("{op}", test_{op}, word_{op}, {a}ULL, {b}ULL, {flags});'
                 for op, a, b, flags in CASES]
        source.write_text(c + '\n'.join(decl) + '\nint main(void) {\n' + '\n'.join(runs) + '\n}\n')
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-O2", "-Wall", "-Werror",
                        "-mmacosx-version-min=26.0", source, assembly, "-o", exe], check=True)
        rows = subprocess.check_output([exe], text=True).splitlines(keepends=True)
        if len(rows) != 2 * len(CASES):
            raise SystemExit("incomplete execution")
        for i, stage in enumerate(("before", "after")):
            (args.directory / (stage + ".txt")).write_text("".join(rows[i::2]))
        print("PASS Apple Silicon", platform.mac_ver()[0], len(OPS), "words", len(CASES), "steps")


if __name__ == "__main__":
    main()
