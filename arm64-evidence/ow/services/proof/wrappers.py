#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Symbolically execute the syscall path of each selected generated AArch64 wrapper."""
from pathlib import Path
import argparse
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "obligations")]
from coverage import inventory
from prove import ARM, ROOT, anchor, prove, z

MIR = ROOT / "rattle/logic/linux/calls/src"
WORDS = HERE / "words.tsv"


def signatures():
    """Recover the language syscall IDs, argument widths and selectors from the MIR table."""
    anchor(MIR / "Translation.antt", "kind_of Param.int = narrow",
           "kind_of (Param.const _) = narrow", "kind_of (Param.flags _) = narrow",
           "kind_of Param.long = wide", "kind_of Param.null = wide")
    anchor(MIR / "Proofs.antt",
           "Param.int ∷ cond fills (Param.outIovec 2) (Param.inIovec 2) ∷ Param.iovcnt 1 ∷ options",
           "with_flags ↦ [ Param.long, Param.long, Param.int ]",
           'row (cond fills "recvmsg" "sendmsg") (cond fills Sysno.recvmsg Sysno.sendmsg) '
           '(cond fills 47 46) Result.wide [ Param.int, Param.long, Param.int ]')
    result = {}
    txt = (MIR / "Rows.antt").read_text()
    for name, call, nr, kind, params in re.findall(
            r'row "(\w+)" Sysno\.(\w+) (\d+) Model\.(\w+)\s*\[([^]]*)\]', txt):
        args = [p.strip().replace("Model.", "") for p in params.split(",") if p.strip()]
        result[name] = call, int(nr), kind, args
    for name, nr in re.findall(r'\("(\w+)", Sysno\.\w+, (\d+)\)', (MIR / "Proofs.antt").read_text()):
        if name in ("readv", "writev", "preadv", "pwritev", "preadv2", "pwritev2"):
            extra = ["long", "long", "int"] if name.endswith("2") else ["long"] if name[0] == "p" else []
            result[name] = name, int(nr), "wide", ["int", "iovec", "long", *extra]
    for name, nr in (("sendmsg", 46), ("recvmsg", 47)):
        result[name] = name, nr, "wide", ["int", "message", "int"]
    return result


def emitted(directory, rows):
    for _, name, *_ in rows:
        code = (directory / f"_{name}.bin").read_bytes()
        words = struct.unpack(f"<{len(code) // 4}I", code)
        print(name, " ".join(f"{word:08x}" for word in words), sep="\t")


def flags(bits):
    # Reference definition by field selection, independent of the generated shifts/XORs.
    return z.Concat(z.Extract(63, 18, bits), z.Extract(15, 14, bits),
                    z.Extract(17, 16, bits), z.Extract(13, 0, bits))


def narrow(word):
    return z.ZeroExt(32, z.Extract(31, 0, word))


def step_path(code, start, answer, success, clock):
    """One acyclic path. Unknown words and unhandled control flow fail closed."""
    r = list(start)
    pc, call, nonnegative = 0, None, None
    facts = []
    if clock:
        # Relocations resolve the settings address. Assume its clock slot is zero.
        # adrp, add, ldr, cbnz (not taken), b +28. No vDSO instruction executes.
        if code[:5] != [0x90000009, 0x91000129, 0xf9400d29, 0xb5000049, 0x14000007]:
            raise ValueError("clock dispatch changed")
        pc, r[9] = 11, z.BitVecVal(0, 64)
    while pc < len(code):
        w = code[pc]
        d, n, m = w & 31, w >> 5 & 31, w >> 16 & 31
        if w & 0xffe0ffe0 == 0x2a0003e0:       # mov wd, wm
            r[d] = narrow(r[m])
        elif w & 0xffe00000 == 0xd2800000:     # movz xd, imm16
            r[d] = z.BitVecVal(w >> 5 & 65535, 64)
        elif w & 0xffc00000 == 0xd3400000:     # ubfm aliases
            rot, end = w >> 16 & 63, w >> 10 & 63
            if end == 63:
                r[d] = z.LShR(r[n], rot)
            elif rot == end + 1:
                r[d] = r[n] << (64 - rot)
            else:
                raise ValueError("unsupported bitfield instruction")
        elif w & 0xffe0fc00 in (0xaa000000, 0xca000000):  # orr or eor, no shift
            left = z.BitVecVal(0, 64) if n == 31 else r[n]
            r[d] = left | r[m] if w >> 24 == 0xaa else left ^ r[m]
        elif w & 0xffe0001f == 0xd4000001 and call is None:  # svc
            call = (r[8], r[:6], w >> 5 & 65535)
            r[0] = answer
        elif w == 0xf100013f:                  # cmp x9, 0
            nonnegative = r[9] >= 0
        elif w == 0x5400004a and nonnegative is not None:  # b.ge +8
            facts.append(nonnegative == success)
            pc += int(success)
        elif w == 0x1400000c:                  # b +48
            pc += 11
        elif w == 0xd65f03c0 and pc == len(code) - 1 and call is not None:
            return r, call, facts
        else:
            raise ValueError(f"unrecognized instruction or control flow at {pc}: {w:08x}")
        pc += 1
    raise ValueError("no return")


def conditions(name, code, number, own, params, answer, success):
    x = [z.BitVec(f"x{i}", 64) for i in range(31)]
    out, (nr, words, label), facts = step_path(code, x, answer, success, name == "clock_gettime")
    expected = list(x[:6])
    for i, p in enumerate(params[:6]):
        if p.split()[0] in ("int", "const", "flags"):
            expected[i] = narrow(x[i])
    if name in ("openat", "pipe2"):
        i = 2 if name == "openat" else 1
        expected[i] = flags(expected[i])
    tagged = name in ("openat", "pipe2", "fcntl_getfl")
    result = flags(answer) if success and name == "fcntl_getfl" else answer
    # In particular no wrapper writes any memory, or changes the link register.
    return [nr == number, label == (own if tagged else 0), *facts, out[9] == result,
            *(a == b for a, b in zip(words, expected)),
            *(out[i] == x[i] for i in range(31) if i not in (0, 1, 2, 3, 4, 5, 8, 9, 16, 17))]


def check(rows):
    code = {}
    for line in WORDS.read_text().splitlines():
        name, *words = line.split()
        if name in code:
            raise ValueError(f"duplicate {name}")
        code[name] = [int(x, 16) for x in words]
    if list(code) != [row[1] for row in rows]:
        raise ValueError("program and service sets differ")
    sig = signatures()
    declared = re.findall(r'pub service_(\w+) : Dispatch "(\w+)" (\d+) (\d+)',
                          (HERE / 'src/Lib.antt').read_text())
    expected = [(name, name, str(sig[name][1]), mask) for _, name, _, _, mask, *_ in rows]
    if declared != expected:
        raise ValueError("AnTT manifest and ABI signatures differ")
    numbers = (ARM / "proofs/refinement/linux/specs/CallNumbers.antt").read_text()
    body = numbers.split("common_numbers = [", 1)[1].split("]", 1)[0]
    own = {int(a): int(b) for a, b in re.findall(r"\((\d+), (\d+)\)", body)}
    ret = z.BitVec("result", 64)
    prove("open flag conversion is an involution", [], flags(flags(ret)) == ret)
    for group, name, call, nr, mask, *_ in rows:
        kind, mir_nr, result, params = sig[name]
        narrow_mask = sum(1 << i for i, p in enumerate(params) if p.split()[0] in ("int", "const", "flags"))
        if call != kind or own[int(nr)] != mir_nr or narrow_mask != int(mask):
            raise ValueError(f"{name}: mismatched MIR signature or number")
        for success in (True, False):
            limits = {"zero": 1, "unsigned": 1 << 32, "small": 1 << 31, "wide": 1 << 63}
            pre = [z.ULT(ret, limits[result])] if success else [ret >= -4095, ret < 0]
            answers = conditions(name, code[name], int(nr), mir_nr, params, ret, success)
            if name == "fcntl_getfl" and success:
                answers.append(z.ULT(flags(ret), 1 << 32))
            prove(f"{group} {name} {'success' if success else 'errno'}", pre, *answers)

    # Replacing a real shift by another legal shift must break the specification.
    wrong = code["openat"].copy()
    i = wrong.index(0xd34efc50)
    wrong[i] ^= 1 << 16
    test = conditions("openat", wrong, 56, 257, sig["openat"][3], ret, True)
    solver = z.Solver()
    solver.add(ret == 3, z.Not(z.And(*test)))
    if solver.check() != z.sat:
        raise ValueError("altered openat flag conversion did not yield a counterexample")
    print("SAT altered openat shift, counterexample for x2", solver.model()[z.BitVec("x2", 64)])
    print(f"PASS {len(rows)} wrappers, two reply classes each")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, help="generator's out/linux directory")
    args = parser.parse_args()
    services = inventory()
    if args.extract:
        emitted(args.extract, services)
    else:
        check(services)
