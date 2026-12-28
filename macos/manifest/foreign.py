# SPDX-License-Identifier: Apache-2.0
"""The import table of a program with foreign code, and Darwin's calling rules for it."""
import re
import struct

import layout

# The kinds of the table's entries. rattle/compiler/backend/aarch64/hosted/src/table.rt
IMPORT, EXPORT = 0xf4, 0xcc

# Bytes and signedness of what goes in an integer register or a stack slot. "f" is a float register.
SCALARS = {"bool": (1, False), "u8": (1, False), "i8": (1, True), "c_char": (1, True), "c_uchar": (1, False),
           "c_schar": (1, True), "u16": (2, False), "i16": (2, True), "c_ushort": (2, False),
           "c_short": (2, True), "u32": (4, False), "i32": (4, True), "char": (4, False),
           "c_int": (4, True), "c_uint": (4, False), "u64": (8, False), "i64": (8, False),
           "usize": (8, False), "isize": (8, False), "c_long": (8, False), "c_ulong": (8, False),
           "size_t": (8, False), "f32": "f", "f64": "f"}
# libSystem passes these functions' extra arguments on the stack, which a fixed declaration can't say.
VARIADIC = {"printf", "fprintf", "sprintf", "snprintf", "asprintf", "dprintf", "scanf", "fscanf",
            "sscanf", "open", "openat", "fcntl", "ioctl", "syslog", "execl", "execle", "execlp"}


def table(data):
    """The table's bytes, the positions of its imports' jumps and of its exports' jumps."""
    h = layout.header(data, 1)
    rows = list(layout.SECTION.iter_unpack(layout.span(data, h[6], h[12] * layout.SECTION.size)))
    names = layout.span(data, *rows[h[13]][4:6])
    found = [r for r in rows if names[r[0]:].startswith(b".rattle.imports\0")]
    if len(found) != 1:
        raise ValueError("expected one imports section")
    body = layout.span(data, *found[0][4:6])
    if not body.startswith(layout.MAIN) or layout.TABLE + len(body) > layout.PAGE:
        raise ValueError("expected a main program's import table within one page")
    imports, exports, at = {}, {}, len(layout.MAIN)
    while at < len(body):
        kind, end = body[at], body.find(b"\0", at)
        if kind not in (IMPORT, EXPORT) or end < 0:
            raise ValueError("unknown entry in the import table")
        name = body[at+1:end].decode("ascii")
        start = (end + 8) & -8
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or name in imports or name in exports:
            raise ValueError(f"invalid or repeated foreign name {name!r}")
        if kind == IMPORT:
            if not body.startswith(layout.GOT, start):
                raise ValueError(f"malformed import {name}")
            imports[name], at = start, start + len(layout.GOT)
        else:
            exports[name], at = start, start + layout.EXPORT
    return body, imports, exports


def joined(data, body, exports):
    """The joined image: the table as the join filled it in, and the program."""
    filled = bytearray(body)
    for pos in exports.values():
        filled[pos:pos+layout.EXPORT] = layout.span(data, layout.TABLE + pos, layout.EXPORT)
    fixed, program = layout.unpack(data, bytes(filled))
    return fixed, unmarked(program)


def unmarked(program):
    """The program with other names for its exports, which the table reaches by address. The Mac's
    writer takes a program with a symbol `export NAME` for a library, whose start and threads differ."""
    h, program = layout.header(program, 3), bytearray(program)
    rows = list(layout.SECTION.iter_unpack(layout.span(program, h[6], h[12] * layout.SECTION.size)))
    for symbols in [row for row in rows if row[1] == 2]:
        at, size = rows[symbols[6]][4:6]
        program[at:at+size] = program[at:at+size].replace(b"\0export ", b"\0Export ")
    return bytes(program)


def blocks(source):
    """The bodies of the `extern "C"` blocks, and the source without its comments."""
    source = re.sub(r"//[^\n]*", "", source)
    return re.findall(r'\bextern\s+"C"\s*\{([^{}]*)\}', source), source


def split(args):
    parts, depth, start = [], 0, 0
    for i, c in enumerate(args):
        depth += c in "([<"
        depth -= c in ")]>" and args[i-1:i+1] != "->"
        if c == "," and not depth:
            parts.append(args[start:i])
            start = i + 1
    return [p.strip() for p in [*parts, args[start:]] if p.strip()]


def classes(name, kind):
    """What a parameter of this type takes, in Rattle's C interface."""
    if kind in SCALARS:
        return [SCALARS[kind]]
    if re.match(r"(&\s*('\w+\s+)?(mut\s+)?\[)", kind) and ";" not in kind:
        return [(8, False), (8, False)]
    if kind.startswith(("*", "&", "NonNull<", "Option<&", "Option<NonNull<", "Option<extern", 'extern "C" fn')):
        return [(8, False)]
    raise ValueError(f"{name}: the Mac build can't pass a parameter of type {kind!r}")


def declarations(sources):
    """The C imports of these crate sources: link name to the classes of its parameters."""
    found = {}
    for text in sources:
        for block in blocks(text)[0]:
            for attrs, name, args in re.findall(
                    r'((?:#\[[^\]]*\]\s*)*)(?:pub\s+)?(?:safe\s+|unsafe\s+)?fn\s+(\w+)\s*(?:<[^>]*>)?\s*'
                    r'\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)', block):
                renamed = re.search(r'link_name\s*=\s*"(\w+)"', attrs)
                symbol = renamed.group(1) if renamed else name
                kinds = [p.partition(":")[2].strip() for p in split(args)]
                shape = [c for kind in kinds for c in classes(symbol, kind)]
                if found.setdefault(symbol, shape) != shape:
                    raise ValueError(f"{symbol}: two declarations with different parameters")
    return found


def exported(sources):
    """The exports of these crate sources: name to the number of integer parameters."""
    found = {}
    for text in sources:
        source = blocks(text)[1]
        for attr, name, args in re.findall(
                r'#\[\s*(?:unsafe\(\s*)?(no_mangle|export_name\s*=\s*"\w+")[^\]]*\]\s*(?:#\[[^\]]*\]\s*)*'
                r'(?:pub\s+)?extern\s+"C"\s+fn\s+(\w+)\s*\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)', source):
            symbol = attr.split('"')[1] if '"' in attr else name
            found[symbol] = len(split(args))
    return found


def shims(text):
    """The parameters of the Rust shims that `rattle shims` wrote."""
    found = {}
    for symbol, args in re.findall(r'unsafe extern "C" fn (rattle_shim_\w+)\(([^)]*)\) -> ', text):
        shape = []
        for arg in split(args):
            kind = arg.partition(": ")[2]
            if kind in SCALARS:
                shape.append(SCALARS[kind])
            elif kind.startswith(("*mut ", "*const ", "Box<", 'extern "C" fn', 'unsafe extern "C" fn')):
                shape.append((8, False))
            else:
                raise ValueError(f"{symbol}: unknown shim parameter {kind!r}")
        found[symbol] = shape
    return found


def veneer(name, shape):
    """Extend narrow arguments, which Darwin's callee expects, and pack those on the stack.

    None if the guest's Linux rules already are what Darwin expects.
    """
    ints = [c for c in shape if c != "f"]
    if len(shape) - len(ints) > 8:
        raise ValueError(f"{name}: more than eight float parameters")
    narrow = any(size < 4 for size, _ in ints[:8]) or any(size == 1 for size, _ in ints)
    if not narrow and len(ints) <= 8:
        return None
    lines = [".p2align 2", f"_rat_abi_{name}:"]
    for i, (size, signed) in enumerate(ints[:8]):
        if size < 4:
            extend = ("s" if signed else "u") + "xt" + ("b" if size == 1 else "h")
            lines.append(f"{extend} w{i}, w{i}")
    if len(ints) <= 8:
        return lines + [f"b _{name}"]
    if len(ints) > 24:
        raise ValueError(f"{name}: more than 24 parameters")
    reserve = ((len(ints)-8)*8 + 15) & -16
    lines += ["stp x29, x30, [sp, #-16]!", "mov x29, sp", f"sub sp, sp, #{reserve}"]
    offset = 0
    for i, (size, _) in enumerate(ints[8:]):
        offset = (offset + size-1) & -size
        suffix, reg = {1: ("b", "w9"), 2: ("h", "w9"), 4: ("", "w9"), 8: ("", "x9")}[size]
        lines += [f"ldr{suffix} {reg}, [x29, #{16+i*8}]", f"str{suffix} {reg}, [sp, #{offset}]"]
        offset += size
    return lines + [f"bl _{name}", "mov sp, x29", "ldp x29, x30, [sp], #16", "ret"]
