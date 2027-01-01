# SPDX-License-Identifier: Apache-2.0
"""Preserve the Rattle hosted linker's import distances in an arm64 Mach-O."""
import re
import struct

# rattle/compiler/backend/aarch64/hosted/src/{elf,table,image}.rt
ELF = b"\x7fELF\x02\x01\x01"
PAGE = 65536
TABLE = 4096
PROGRAM = PAGE * 2
HEADER = struct.Struct("<16sHHIQQQIHHHHHH")
SECTION = struct.Struct("<IIQQQQIIQQ")
SEGMENT = struct.Struct("<IIQQQQQQ")
MAIN = struct.pack("<6IQ", 0xd1002033, 0xd503201f, 0x10000090, 0xf9400211,
                   0x8b110210, 0xd61f0200, 0)
GOT = struct.pack("<3I", 0x90000010, 0xf9400210, 0xd61f0200)
EXPORT = 24
LIBC = {"exit", "mprotect", "pthread_create", "pthread_detach", "pthread_getspecific",
        "pthread_key_create", "pthread_self", "pthread_setspecific"}
NAME = r"rattle_shim_[A-Za-z0-9_]+_[0-9a-f]{16}"


def header(data, kind):
    if len(data) < HEADER.size:
        raise ValueError("truncated ELF")
    h = HEADER.unpack_from(data)
    if not h[0].startswith(ELF) or h[1:4] != (kind, 183, 1) or h[8:10] != (64, 56):
        raise ValueError("unexpected AArch64 ELF header")
    return h


def span(data, at, n):
    if at < 0 or n < 0 or at + n > len(data):
        raise ValueError("truncated file")
    return data[at:at+n]


def imports(data):
    h = header(data, 1)
    if h[10:] != (0, 64, 6, 5):
        raise ValueError("expected an executable's six-section imports object")
    rows = list(SECTION.iter_unpack(span(data, h[6], 6 * SECTION.size)))
    info = rows[1]
    names = span(data, *rows[5][4:6])
    if (info[1:4] != (1, 6, 0) or info[8] != 8
            or not names.startswith(b".rattle.imports\0", info[0])):
        raise ValueError("unknown imports section")
    table = span(data, *info[4:6])
    if not table.startswith(MAIN) or TABLE + len(table) > PAGE:
        raise ValueError("expected the release AArch64 main table within one page")
    jumps = {}
    at = len(MAIN)
    while at < len(table):
        end = table.find(b"\0", at)
        if table[at] != 0xf4 or end < 0:
            raise ValueError("expected imports only, without exports")
        symbol = table[at+1:end].decode("ascii")
        start = (end + 8) & -8
        if (symbol in jumps or (symbol not in LIBC and not re.fullmatch(NAME, symbol))
                or any(table[end:start]) or not table.startswith(GOT, start)):
            raise ValueError(f"unknown or malformed import {symbol!r}")
        jumps[symbol] = start
        at = start + len(GOT)
    if not LIBC < jumps.keys():
        raise ValueError("missing runtime or AnTT imports")
    return table, jumps


def descriptor(table):
    # Image::stubs needs an ELF address space, not a Linux runtime. Only
    # .rattle.imports and one string table survive in this intermediate.
    names = b"\0.rattle.imports\0.shstrtab\0"
    out = bytearray(TABLE)
    HEADER.pack_into(out, 0, ELF, 3, 183, 1, TABLE, 64, 128, 0, 64, 56, 1, 64, 3, 2)
    extent = len(out) + len(table)
    SEGMENT.pack_into(out, 64, 1, 5, 0, 0, 0, extent, extent, PAGE)
    SECTION.pack_into(out, 192, 1, 1, 6, TABLE, TABLE, len(table), 0, 0, 8, 0)
    SECTION.pack_into(out, 256, names.index(b".shstrtab"), 3, 0, 0, 320, len(names), 0, 0, 1, 0)
    out[320:320+len(names)] = names
    return bytes(out) + table


def unpack(joined, table):
    h = header(joined, 3)
    if h[5] != PAGE or h[10] != 5:
        raise ValueError("unexpected hosted program placement")
    fixed = span(joined, TABLE, len(table))
    if fixed[:24] != table[:24] or fixed[32:] != table[32:]:
        raise ValueError("import table changed during link")
    program = joined[PROGRAM:]
    inner = header(program, 3)
    delta, = struct.unpack_from("<Q", fixed, 24)
    if TABLE + 24 + delta != PROGRAM + inner[4]:
        raise ValueError("hosted main does not reach program entry")
    segments = SEGMENT.iter_unpack(span(program, inner[5], inner[10] * SEGMENT.size))
    loads = [s for s in segments if s[0] == 1]
    if ([s[1] for s in loads] != [4, 5, 6] or loads[0][3] != 0
            or not loads[1][3] <= inner[4] < loads[1][3] + loads[1][5]):
        raise ValueError("unexpected Rattle program segments")
    return fixed, program


def abi(source):
    # shims.rt has already split each slice into two words. Pointers, Box,
    # usize, u64 and u32 use one register apiece. Darwin packs stack slots
    # by natural alignment. AAPCS64 assigns a full word even to a bool.
    functions = {}
    for symbol, args in re.findall(r'unsafe extern "C" fn (\w+)\(([^)]*)\) -> ', source):
        if not re.fullmatch(NAME, symbol) or symbol in functions:
            raise ValueError("unexpected generated shim")
        sizes = []
        for arg in args.split(", ") if args else []:
            kind = arg.partition(": ")[2]
            if kind.startswith(("*mut ", "*const ", "Box<")) or kind in ("usize", "u64"):
                sizes.append(8)
            elif kind in ("bool", "u32"):
                sizes.append(1 if kind == "bool" else 4)
            else:
                raise ValueError(f"unknown AnTT parameter: {arg}")
        functions[symbol] = sizes
    if not functions or len(functions) != source.count('unsafe extern "C" fn '):
        raise ValueError("expected generated AnTT shims")
    return functions


def veneer(name, widths):
    # Only narrow register arguments need caller extension. The generated
    # facade has integer/pointer parameters only, and no indirect returns.
    lines = [f"_rat_abi_{name}:"]
    for i, size in enumerate(widths[:8]):
        if size == 1:
            lines.append(f"and w{i}, w{i}, #1")
    if len(widths) <= 8:
        return lines + [f"b _{name}"]
    if len(widths) > 24:
        raise ValueError("unsupported AnTT argument count")
    reserve = ((len(widths)-8)*8 + 15) & -16
    lines += ["stp x29, x30, [sp, #-16]!", "mov x29, sp", f"sub sp, sp, #{reserve}"]
    offset = 0
    for i, width in enumerate(widths[8:]):
        offset = (offset + width-1) & -width
        suffix, reg = {1: ("b", "w9"), 4: ("", "w9"), 8: ("", "x9")}[width]
        lines += [f"ldr{suffix} {reg}, [x29, #{16+i*8}]",
                  f"str{suffix} {reg}, [sp, #{offset}]"]
        offset += width
    return lines + [f"bl _{name}", "mov sp, x29", "ldp x29, x30, [sp], #16", "ret"]


def bridge(fixed, jumps, functions, exports=None):
    # rat_enter has replaced SP. Supply the libc main arguments expected by
    # table::first_code. That exact code sets x19 and follows the joined delta.
    lines = [".section __RIMPORT,__text,regular,pure_instructions", ".p2align 3",
             ".globl _rat_host", "_rat_host:", "ldr x0, [sp]", "add x1, sp, #8",
             "add x2, x1, x0, lsl #3", "add x2, x2, #8", "b L_main",
             f".space {TABLE-20}", "L_main:", ".byte " + ",".join(map(str, fixed[:32]))]
    at = 32
    veneers = []
    exports = exports or {}
    slots = sorted([*((pos, name) for name, pos in jumps.items()),
                    *((pos, name) for name, pos in exports.items())])
    for pos, name in slots:
        if name in exports:
            # The joined export jump is position independent. C code calls it by name.
            lines += [f".space {pos-at}", f".globl _{name}", f"_{name}:",
                      ".byte " + ",".join(map(str, fixed[pos:pos+EXPORT]))]
            at = pos + EXPORT
            continue
        dest = name
        if name == "pthread_create":
            dest = "rat_host_spawn"
        elif name not in LIBC and functions is not None:
            if name not in functions:
                raise ValueError("missing generated shim " + name)
            widths = functions[name]
            if len(widths) > 8 or 1 in widths:
                dest = "rat_abi_" + name
                veneers.extend(veneer(name, widths))
        lines += [f".space {pos-at}", f"adrp x16, _{dest}@GOTPAGE",
                  f"ldr x16, [x16, _{dest}@GOTPAGEOFF]", "br x16"]
        at = pos + len(GOT)
    lines += [f".space {PROGRAM-TABLE-at}", ".text", ".p2align 2", *veneers]
    return "\n".join(lines) + "\n"
