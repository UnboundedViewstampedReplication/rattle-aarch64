#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Runs the runtime's file and socket calls against stand-ins that overwrite what C may overwrite.

A small program makes each call through the gate as a compiled program does, with a value in every
register. It is linked with shim.c and gate.s as link.sh builds them, and with a stand-in for each
libSystem function. A stand-in records its arguments and its stack's alignment, then overwrites x1 to
x17, all vector registers that C may change and the flags. The check compares the arguments, the
result or Linux error number, the memory written and every register that Linux keeps."""
import argparse
from pathlib import Path
import platform
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parent.parent / "rattle/compiler/backend/aarch64/macos"
WORDS = 31 + 2 + 64  # x0 to x30, the flags, sp and v0 to v31
ANY = None


def le(n, size):
    return n.to_bytes(size, "little").hex()


# The guest's memory, by name: its bytes at the start and, if a call writes there, at the end.
ADDRESS = bytes([2, 0, 0x12, 0x34, 127, 0, 0, 1]) + bytes(8)  # Linux: a u16 family, 2
MEMORY = [("path", b"a/file\0"), ("data", b"wxyz"), ("read", bytes(4)), ("recv", bytes(4)),
          ("address", ADDRESS), ("peer", bytes(16)), ("length", (16).to_bytes(4, "little")),
          ("status", bytes(128))]
STATUS = bytearray(128)
for at, size, value in ((8, 8, 0x1111), (16, 4, 0o100640), (20, 4, 3), (24, 4, 501), (28, 4, 20),
                        (48, 8, 0x123456789), (56, 4, 4096), (64, 8, 7)):
    STATUS[at:at + size] = value.to_bytes(size, "little")
WRITTEN = {"read": b"ABCD", "recv": b"ABCD", "peer": ADDRESS, "status": bytes(STATUS)}

# libSystem name, Linux call, arguments, Darwin's answer on success, its error on the second call with
# Linux's number for it, and what the stand-in must receive. `&x` is the guest's memory x. A string at
# the end is the bytes behind a pointer argument.
DARWIN_ADDRESS = "10021234" "7f000001" + "00" * 8
CALLS = [
    ("openat", 56, [-100, "&path", 0o101, 0o640], 7, "ENOENT", 2,
     [-2, "&path", 0x201, ANY, ANY, ANY], 0o640, b"a/file".hex()),
    ("read", 63, [7, "&read", 4], 4, "EAGAIN", 11, [7, "&read", 4], ANY, ""),
    ("write", 64, [7, "&data", 4], 4, "ENOSPC", 28, [7, "&data", 4], ANY, b"wxyz".hex()),
    ("lseek", 62, [7, 100, 0], 100, "EOVERFLOW", 75, [7, 100, 0], ANY, ""),
    ("fstat", 80, [7, "&status"], 0, "EBADF", 9, [7, ANY], ANY, ""),
    ("close", 57, [7], 0, "EINTR", 4, [7], ANY, ""),
    ("socket", 198, [2, 1, 0], 9, "EMFILE", 24, [2, 1, 0], ANY, ""),
    ("bind", 200, [9, "&address", 16], 0, "EADDRINUSE", 98, [9, ANY, 16], ANY, DARWIN_ADDRESS),
    ("listen", 201, [9, 5], 0, "EOPNOTSUPP", 95, [9, 5], ANY, ""),
    ("accept", 202, [9, "&peer", "&length"], 11, "ECONNABORTED", 103, [9, ANY, ANY], ANY, ""),
    ("connect", 203, [9, "&address", 16], 0, "ECONNREFUSED", 111, [9, ANY, 16], ANY, DARWIN_ADDRESS),
    ("sendto", 206, [9, "&data", 4, 0x4000, 0, 0], 4, "EPIPE", 32,
     [9, "&data", 4, 0x80000, 0, 0], ANY, b"wxyz".hex()),
    ("recvfrom", 207, [9, "&recv", 4, 0x40, 0, 0], 4, "ECONNRESET", 104,
     [9, "&recv", 4, 0x80, 0, 0], ANY, ""),
    ("shutdown", 210, [9, 1], 0, "ENOTCONN", 107, [9, 1], ANY, ""),
]
NAMES = [c[0] for c in CALLS] + ["fcntl"]


def wrappers():
    out = [".text", ".p2align 2"]
    for i, name in enumerate(NAMES):
        clobber = [f"mov x{n}, #{0xBAD0 + n}" for n in range(1, 18)]
        vectors = [f"movi v{n}.16b, #0xa5" for n in (*range(8), *range(16, 32))]
        # C has to keep only the low halves of v8 to v15.
        vectors += [f"mov v{n}.d[1], x1" for n in range(8, 16)]
        out += [f".globl _{name}", f"_{name}:", "mov x9, sp", "adrp x10, _seen@PAGE",
                "add x10, x10, _seen@PAGEOFF", "stp x0, x1, [x10]", "stp x2, x3, [x10, #16]",
                "stp x4, x5, [x10, #32]", "ldr x11, [x9]", "stp x11, x9, [x10, #48]",
                "stp x29, x30, [sp, #-16]!", "mov x29, sp", f"mov x0, #{i}", "bl _double_body",
                *clobber, *vectors, "mov x17, #0x90000000", "msr nzcv, x17", "mov x17, #0xbae1",
                "ldp x29, x30, [sp], #16", "ret"]
    out += [".globl __exit", "__exit:", "b _report"]
    return "\n".join(out) + "\n"


def take(buffer, case, when):
    """Writes every register to a buffer. x16 and x17 are the gate's own."""
    out = ["adrp x16, _results@PAGE", "add x16, x16, _results@PAGEOFF",
           f"mov x17, #{(2 * case + when) * WORDS * 8}", "add x16, x16, x17"]
    out += [f"str x{n}, [x16, #{8 * n}]" for n in range(31) if n not in (16, 17, 18)]
    out += ["mrs x17, nzcv", "str x17, [x16, #248]", "mov x17, sp", "str x17, [x16, #256]",
            "add x17, x16, #264"]
    out += [f"str q{n}, [x17], #16" for n in range(32)]
    return out


def guest():
    out = [".data", ".p2align 4", ".globl _memory", "_memory:"]
    for name, data in MEMORY:
        out += [f"L_{name}: .byte " + ",".join(map(str, data))]
    out += [".globl _results", ".p2align 3", ".globl _rat_entry",
            "_rat_entry: .quad L_start", ".zerofill __DATA,__bss,_results,"
            f"{2 * 2 * len(CALLS) * WORDS * 8},4", ".text", ".p2align 2", "L_start:"]
    case = 0
    for turn in range(2):
        for name, number, args, *_ in CALLS:
            # A second close, fstat and the rest name the same descriptors: the stand-ins keep none.
            # A different value in each register.
            out += [f"mov x17, #{0x5000 + 64 * case}"]
            for n in range(32):
                out += [f"dup v{n}.2d, x17", "add x17, x17, #1"]
            out += [f"mov x{n}, #{0x1100 + n}" for n in (*range(16), *range(19, 31))]
            for i, value in enumerate(args):
                if isinstance(value, str):
                    out += [f"adrp x{i}, L_{value[1:]}@PAGE", f"add x{i}, x{i}, L_{value[1:]}@PAGEOFF"]
                else:
                    out += [f"mov x{i}, #{value}"]
            out += [f"mov x17, #{0x60000000 if turn else 0xA0000000}", "msr nzcv, x17",
                    f"mov x8, #{number}", *take("before", case, 0),
                    # The stub that the compiler writes for a system call.
                    "mrs x16, TPIDRRO_EL0", "and x16, x16, #0xfffffffffffffff8",
                    "adrp x17, _rat_key_offset@PAGE", "ldr x17, [x17, _rat_key_offset@PAGEOFF]",
                    "ldr x16, [x16, x17]", "str x0, [x16]", "adr x17, 1f", "str x17, [x16, #152]",
                    "b _rat_gate", "1:", *take("after", case, 1)]
            case += 1
    out += ["mov x0, #0", "mov x8, #94", "mrs x16, TPIDRRO_EL0", "and x16, x16, #0xfffffffffffffff8",
            "adrp x17, _rat_key_offset@PAGE", "ldr x17, [x17, _rat_key_offset@PAGEOFF]",
            "ldr x16, [x16, x17]", "str x0, [x16]", "b _rat_gate"]
    return "\n".join(out) + "\n"


def header():
    successes = ", ".join(str(c[3]) for c in CALLS)
    failures = ", ".join(c[4] for c in CALLS)
    size = sum(len(data) for _, data in MEMORY)
    return (f"#define CASES {2 * len(CALLS)}\n#define WORDS {WORDS}\n"
            f"static const char *names[] = {{{', '.join(chr(34) + n + chr(34) for n in NAMES)}}};\n"
            f"static const int successes[] = {{{successes}, 0}};\n"
            f"static const int failures[] = {{{failures}, 0}};\n"
            f"extern unsigned char memory[{size}] __asm__(\"_memory\");\n")


def build(work, plant="", gate=None):
    def run(*args):
        done = subprocess.run(args, cwd=work, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(f"{args[1:4]}: {done.stderr[-2000:]}")

    (work / "doubles.h").write_text(header())
    (work / "wrappers.s").write_text(wrappers())
    (work / "guest.s").write_text(guest())
    (work / "plant.h").write_text("#include <sys/socket.h>\n#include <sys/syscall.h>\n#include <unistd.h>\n"
                                  + plant)
    clang = ("xcrun", "clang", "-arch", "arm64")
    run(*clang, "-O1", "-Wall", "-include", "plant.h", "-c", RUNTIME / "shim.c", "-o", "shim.o")
    run(*clang, "-c", gate or RUNTIME / "gate.s", "-o", "gate.o")
    run(*clang, "-O1", "-Wall", "-Wno-unused-variable", "-I", work, "-c", HERE / "doubles.c", "-o", "doubles.o")
    run(*clang, "-Wa,-L", "-c", "wrappers.s", "-o", "wrappers.o")
    run(*clang, "-Wa,-L", "-c", "guest.s", "-o", "guest.o")
    run(*clang, "shim.o", "gate.o", "doubles.o", "wrappers.o", "guest.o", "-Wl,-no_compact_unwind",
        "-o", "program")


def faults(work):
    """What differs from the table, as lines. An empty list is a pass."""
    done = subprocess.run([work / "program"], capture_output=True, text=True, timeout=30)
    if done.returncode:
        return [f"the program ended with {done.returncode}: {done.stderr[-300:]}"]
    lines = [line.split() for line in done.stdout.splitlines()]
    calls = [w[1:] for w in lines if w[0] == "call" and w[1] != "fcntl"]
    registers = {(int(w[1]), int(w[2])): [int(x, 16) for x in w[3:]] for w in lines if w[0] == "registers"}
    memory = bytes.fromhex(next(w[1] for w in lines if w[0] == "memory"))
    offsets, at = {}, 0
    for name, data in MEMORY:
        offsets[name], at = at, at + len(data)
    found = []
    reached = [c[0] for c in calls]
    wanted = [c[0] for c in CALLS] * 2
    if reached != wanted:
        for name in dict.fromkeys(wanted):
            if reached.count(name) != 2:
                found.append(f"{name}: its stand-in was reached {reached.count(name)} times, not 2")
        if not found:
            found.append(f"the calls came in another order: {reached}")
        return found
    case = 0
    for turn in range(2):
        for (name, _, args, success, _, linux, expect, stack, data), got in zip(CALLS, calls[case:]):
            before, after = registers[case, 0], registers[case, 1]
            where = f"{name} {'failure' if turn else 'success'}"
            if got[1] != "0":
                found.append(f"{where}: sp % 16 is {got[1]}")
            for i, value in enumerate(expect):
                word = int(got[2 + i], 16)
                bits = 32
                if isinstance(value, str):
                    value, bits = before[args.index(value)], 64
                # C leaves the high half of a register open for a 32-bit argument.
                if value is not ANY and word % 2 ** bits != value % 2 ** bits:
                    found.append(f"{where}: argument {i} is {word:#x}, not {value:#x}")
            if stack is not ANY and int(got[8], 16) != stack:
                found.append(f"{where}: the argument on the stack is {int(got[8], 16):#o}, not {stack:#o}")
            seen = got[9] if len(got) > 9 else ""
            if seen != data:
                found.append(f"{where}: the bytes behind its pointer are {seen}, not {data}")
            want = -linux % 2 ** 64 if turn else success
            if after[0] != want:
                found.append(f"{where}: x0 is {after[0]:#x}, not {want:#x}")
            lost = [f"x{n}" for n in range(1, 31) if n not in (16, 17, 18) and before[n] != after[n]]
            lost += [name_ for n, name_ in ((31, "the flags"), (32, "sp")) if before[n] != after[n]]
            lost += [f"v{n}" for n in range(32) if before[33 + 2 * n:35 + 2 * n] != after[33 + 2 * n:35 + 2 * n]]
            if lost:
                found.append(f"{where}: not kept: {' '.join(lost)}")
            case += 1
    for name, data in MEMORY:
        want = WRITTEN.get(name, data)
        here = memory[offsets[name]:offsets[name] + len(data)]
        if name == "length":
            want = (16).to_bytes(4, "little")
        if here != want:
            found.append(f"memory {name}: {here.hex()}, not {want.hex()}")
    return found


PLANTS = [
    ("absent", "#define shutdown(a, b) ((void)(a), (void)(b), 0)\n", "shutdown: its stand-in was reached 0"),
    ("bypassed", "#define write(a, b, c) syscall(SYS_write, a, b, c)\n", "write: its stand-in was reached 0"),
    ("misdirected", "#define connect(a, b, c) bind(a, b, c)\n", "connect: its stand-in was reached 0"),
]


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("This check needs an Apple Silicon Mac.")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        build(work)
        found = faults(work)
        if found:
            raise SystemExit("FAIL\n" + "\n".join(found[:30]))
        print(f"PASS {len(CALLS)} calls, success and failure each: arguments, sp, results, error "
              "numbers, memory and kept registers")
        gate = (RUNTIME / "gate.s").read_text()
        line = "    ldp q16, q17, [x17, #0]\n"
        if gate.count(line) != 2:
            raise ValueError("the control's line is gone")
        (work / "planted.s").write_text(gate.replace(line, "", 1))
        for label, plant, reason, source in [(*p, None) for p in PLANTS] + [
                ("register not restored", "", "not kept: v16 v17", work / "planted.s")]:
            build(work, plant, source)
            found = faults(work)
            hit = [f for f in found if reason in f]
            if not hit:
                raise SystemExit(f"FAIL control {label} was not refused for its reason: {found[:5]}")
            print(f"PASS {label}: refused [{hit[0]}]")
    version = subprocess.run(["xcrun", "clang", "--version"], capture_output=True, text=True).stdout
    print(f"macOS {platform.mac_ver()[0]}, {version.splitlines()[0]}")


if __name__ == "__main__":
    main()
