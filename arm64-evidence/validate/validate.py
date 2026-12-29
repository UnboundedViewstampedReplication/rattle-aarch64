#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compares the functions of a signed Mac program with the MIR that the compiler keeps for them.

  validate.py PREFIX SOURCE [--controls]

PREFIX is an installed kit with the hosted compiler, SOURCE one .rt file. Each function of the program's
crate, and each function that it calls, is run symbolically twice: its MIR, and the words that the signed
file holds for it. Every path must give the same branch conditions, the same calls with the same
arguments, and the same result, as bit-vector terms of the same width. Anything that this script doesn't
model is refused. This is a checking tool: nothing here is a theorem, and README.md has what it assumes."""
import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "macos"), str(HERE.parent / "wc" / "relax")]
import cross  # noqa: E402
import holds  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "macos"))
import unproved  # noqa: E402


class Refused(Exception):
    pass


# Bit-vector terms: tuples that start with the operation and the width. The constructors below keep one
# form for each value that they can, so that equal values of the two sides are equal tuples.
COMMUTING = {"add", "mul", "and", "or", "xor"}


def const(width, value):
    return ("const", width, value % (1 << width))


def var(name, width=64):
    return ("var", width, name)


def is_const(t):
    return t[0] == "const"


def trunc(t, width):
    op, old = t[0], t[1]
    if old == width:
        return t
    if old < width:
        raise Refused("a value is used wider than it is")
    if op == "const":
        return const(width, t[2])
    if op == "zext":
        inner = t[2]
        return trunc(inner, width) if inner[1] >= width else zext(inner, width)
    if op in ("add", "sub", "mul", "and", "or", "xor"):
        return binary(op, trunc(t[2], width), trunc(t[3], width))
    if op == "shl" and is_const(t[3]) and t[3][2] < width:
        return binary("shl", trunc(t[2], width), const(width, t[3][2]))
    if op == "insert" and width <= t[4]:
        return trunc(t[3], width)
    if op == "trunc":
        return trunc(t[2], width)
    return ("trunc", width, t)


def zext(t, width):
    if t[1] == width:
        return t
    if t[1] > width:
        raise Refused("a value is widened to less than it is")
    if is_const(t):
        return const(width, t[2])
    if t[0] == "zext":
        return zext(t[2], width)
    return ("zext", width, t)


def sext(t, width):
    if t[1] == width:
        return t
    if is_const(t):
        value = t[2] - (1 << t[1]) if t[2] >> (t[1] - 1) else t[2]
        return const(width, value)
    return ("sext", width, t)


def binary(op, a, b):
    width = a[1]
    if width != b[1]:
        raise Refused(f"{op} of {width} and {b[1]} bits")
    if is_const(a) and is_const(b):
        x, y = a[2], b[2]
        signed = x - (1 << width) if x >> (width - 1) else x
        return const(width, {"add": lambda: x + y, "sub": lambda: x - y, "mul": lambda: x * y,
                             "and": lambda: x & y, "or": lambda: x | y, "xor": lambda: x ^ y,
                             "shl": lambda: x << y % width, "lshr": lambda: x >> y % width,
                             "ashr": lambda: signed >> y % width}[op]())
    if op in COMMUTING and repr(b) < repr(a):
        a, b = b, a
    zero = const(width, 0)
    if op in ("add", "or", "xor") and zero in (a, b):
        return b if a == zero else a
    if op in ("sub", "shl", "lshr", "ashr") and b == zero:
        return a
    return (op, width, a, b)


def negate(p):
    if is_const(p):
        return const(1, 1 - p[2])
    return p[2] if p[0] == "not" else ("not", 1, p)


def compare(relation, a, b):
    """`eq`, `ult` or `slt` of two values of one width."""
    if a[1] != b[1]:
        raise Refused(f"a comparison of {a[1]} and {b[1]} bits")
    if relation == "eq":
        if is_const(a):
            a, b = b, a
        if is_const(b) and b[2] == 0 and a[0] == "zext" and a[2][1] == 1:
            return negate(a[2])
    if is_const(a) and is_const(b):
        x, y = a[2], b[2]
        if relation == "slt":
            x, y = (v - (1 << a[1]) if v >> (a[1] - 1) else v for v in (x, y))
        return const(1, int(x == y if relation == "eq" else x < y))
    if relation == "eq" and repr(b) < repr(a):
        a, b = b, a
    return (relation, 1, a, b)


def relation(name, signed, a, b):
    less = "slt" if signed else "ult"
    return {"Eq": lambda: compare("eq", a, b), "Ne": lambda: negate(compare("eq", a, b)),
            "Lt": lambda: compare(less, a, b), "Gt": lambda: compare(less, b, a),
            "Le": lambda: negate(compare(less, b, a)), "Ge": lambda: negate(compare(less, a, b))}[name]()


def split(path, predicate):
    """The ways on from `path`: each with whether the predicate holds on it."""
    if is_const(predicate):
        return [(path, bool(predicate[2]))]
    if predicate[0] == "not":
        return [(p, not holds_) for p, holds_ in split(path, predicate[2])]
    for known, value in path:
        if known == predicate:
            return [(path, value)]
    return [(path | {(predicate, True)}, True), (path | {(predicate, False)}, False)]


# MIR, as `mir-text` prints it.
def read_value(text):
    """Rust's debug form of a value as nested (name, [fields]), lists, numbers and strings."""
    tokens = re.findall(r'"[^"]*"|b"[^"]*"|\.\.|[A-Za-z_]\w*|-?\d+|[()\[\]{},:]', text)
    at = 0

    def items(close):
        nonlocal at
        found = []
        while tokens[at] != close:
            found.append(value())
            if tokens[at] == ",":
                at += 1
        at += 1
        return found

    def value():
        nonlocal at
        token = tokens[at]
        at += 1
        if token == "[":
            return items("]")
        if token == "(":
            return ("", items(")"))
        if token.lstrip("-").isdigit():
            return int(token)
        if token.startswith('"'):
            return token[1:-1]
        if at < len(tokens) and tokens[at] == "(":
            at += 1
            return (token, items(")"))
        if at < len(tokens) and tokens[at] == "{":
            at += 1
            fields = {}
            while tokens[at] != "}":
                key = tokens[at]
                if key == "..":
                    at += 1
                    continue
                at += 2
                fields[key] = value()
                if tokens[at] == ",":
                    at += 1
            at += 1
            return (token, fields)
        return (token, [])

    return value()


def read_mir(text):
    """The functions by item id."""
    functions, current = {}, None
    for line in text.splitlines():
        head, _, rest = line.partition(" ")
        if head == "function":
            number, _, name = rest.partition(" ")
            current = functions[int(number)] = {"name": read_value(name)[1]["text"], "body": []}
        elif head.isdigit():
            current["body"].append((int(head), rest))
        else:
            current[head] = read_value(rest)
    for function in functions.values():
        function["body"] = tree(function["body"], 0, [0])
    return functions


def tree(lines, depth, at):
    """The statements from line `at[0]` on at this depth, with the bodies of those that have some."""
    out = []
    while at[0] < len(lines) and lines[at[0]][0] == depth:
        text = lines[at[0]][1]
        if text in ("else", "end", "last") or text.startswith("arm "):
            break
        at[0] += 1
        word, _, rest = text.partition(" ")
        if word == "cond":
            yes = tree(lines, depth + 1, at)
            at[0] += 1
            no = tree(lines, depth + 1, at)
            at[0] += 1
            out.append(("Cond", [read_value(rest), yes, no]))
        elif word == "switch":
            arms = []
            while lines[at[0]][1].startswith("arm "):
                keys = read_value(lines[at[0]][1][4:])
                at[0] += 1
                arms.append((keys, tree(lines, depth + 1, at)))
            at[0] += 1
            last = tree(lines, depth + 1, at)
            at[0] += 1
            out.append(("Switch", [read_value(rest), arms, last]))
        elif text == "block":
            body = tree(lines, depth + 1, at)
            at[0] += 1
            out.append(("Block", [body]))
        else:
            out.append(read_value(text))
    return out


def width_of(ty):
    name, fields = ty
    if name == "Bool":
        return 8
    if name == "Unit":
        return 0
    if name == "Usize" or name == "Isize":
        return 64
    if name == "Int":
        bits = re.fullmatch(r"[UI](8|16|32|64|size)", fields[0][0])
        if bits:
            return 64 if bits[1] == "size" else int(bits[1])
    raise Refused(f"not supported: the type {name}{fields}")


def is_signed(ty):
    return ty[0] == "Isize" or ty[0] == "Int" and ty[1][0][0].startswith("I")


NEVER_RETURNS = "std::os::linux::exit_group"
ASSUMED = {"std::rt::enter_main", NEVER_RETURNS}


class Mir:
    def __init__(self, functions):
        self.functions = functions

    def signature(self, function):
        # The assumed functions don't return a value, and `exit_group` never returns.
        result = 0 if function["name"] in ASSUMED else width_of(function["result"])
        return [width_of(t) for t in function["parameters"]], result

    def outcomes(self, function, arguments=None):
        """Each path as (conditions, calls, result). `arguments` are the parameters' values."""
        widths, result = self.signature(function)
        if function["generics"] != 0:
            raise Refused("not supported: a generic function")
        locals_ = {i: arguments[i] if arguments else trunc(var(f"a{i}"), w)
                   for i, w in enumerate(widths) if w}
        done = []
        for state in self.run(function, function["body"], (locals_, frozenset(), ())):
            status, (values, path, calls), value = state
            if status == "stop":
                done.append((path, calls, None))
            elif status == "return":
                if result and (value is None or value[1] != result):
                    raise Refused("MIR returns a value of another width")
                done.append((path, calls, value if result else None))
            else:
                raise Refused("MIR runs off the end of a function")
        return done

    def operand(self, values, operand):
        kind, fields = operand
        if kind in ("Copy", "Move"):
            if fields[0] not in values:
                raise Refused(f"MIR reads local {fields[0]} before it has a value")
            return values[fields[0]]
        if kind == "Constant":
            ty, value = fields
            if ty[0] == "Unit":
                return None
            if ty[0] in ("Int", "Bool", "Usize", "Isize"):
                return const(width_of(ty), value)
        raise Refused(f"not supported: the MIR operand {operand}")

    def rvalue(self, values, rvalue):
        kind, fields = rvalue
        if kind == "Operand":
            return self.operand(values, fields[0])
        if kind == "Binary":
            (op, mode), ty = fields[0], fields[1]
            a, b = self.operand(values, fields[2]), self.operand(values, fields[3])
            width, signed = width_of(ty), is_signed(ty)
            if op in ("Eq", "Ne", "Lt", "Gt", "Le", "Ge"):
                return zext(relation(op, signed, a, b), 8)
            if op in ("Shl", "Shr"):
                if not is_const(b) or b[2] >= width:
                    raise Refused("not supported: a shift by an amount that isn't a constant")
                return binary("shl" if op == "Shl" else "ashr" if signed else "lshr", a, const(width, b[2]))
            wrapping = [m[0] for m in mode] in ([], ["Wrapping"])
            names = {"Add": "add", "Sub": "sub", "Mul": "mul", "BitAnd": "and", "BitOr": "or",
                     "BitXor": "xor", "WrappingAdd": "add", "WrappingSub": "sub", "WrappingMul": "mul"}
            if op in names and wrapping:
                return binary(names[op], a, b)
            raise Refused(f"not supported: the MIR operation {op}{[m[0] for m in mode]}")
        if kind in ("Cast", "TruncatingCast"):
            source, target = fields[0], fields[1]
            value, width = self.operand(values, fields[2]), width_of(target)
            if width <= value[1]:
                return trunc(value, width)
            return sext(value, width) if is_signed(source) else zext(value, width)
        raise Refused(f"not supported: the MIR value {kind}")

    def run(self, function, statements, state):
        """Each way through: ("next" | "exit" | "return" | "stop", state, value or depth)."""
        states, finished = [state], []
        for statement in statements:
            ahead = []
            for current in states:
                for status, after, value in self.step(function, statement, current):
                    if status == "next":
                        ahead.append(after)
                    else:
                        finished.append((status, after, value))
            states = ahead
        return finished + [("next", s, None) for s in states]

    def step(self, function, statement, state):
        values, path, calls = state
        kind, fields = statement
        if kind == "Assign":
            return [("next", ({**values, fields[0]: self.rvalue(values, fields[1])}, path, calls), None)]
        if kind == "Return":
            return [("return", state, self.operand(values, fields[0]))]
        if kind == "Unreachable":
            return []
        if kind == "Call":
            target, reference, operands = fields
            if reference[0] != "Function" or reference[1][1]:
                raise Refused("not supported: a call that isn't to one function without generics")
            number = reference[1][0][1]["hash"]
            if number not in self.functions:
                raise Refused("a call's function is in no file of MIR")
            callee = self.functions[number]
            widths, result = self.signature(callee)
            passed = tuple(self.operand(values, o) for o, w in zip(operands, widths) if w)
            if len(operands) != len(widths) or [p[1] for p in passed] != [w for w in widths if w]:
                raise Refused("a call's arguments don't fit its function")
            after = calls + ((callee["name"], passed),)
            if callee["name"] == NEVER_RETURNS:
                return [("stop", (values, path, after), None)]
            answer = trunc(var(f"ret{len(calls)}"), result) if result else None
            return [("next", ({**values, target: answer}, path, after), None)]
        if kind == "Cond":
            predicate = self.operand(values, fields[0])
            predicate = negate(compare("eq", predicate, const(predicate[1], 0)))
            out = []
            for way, taken in split(path, predicate):
                out += self.run(function, fields[1] if taken else fields[2], (values, way, calls))
            return out
        if kind == "Switch":
            value, out, open_ = self.operand(values, fields[0]), [], [path]
            for keys, body in fields[1]:
                for key in keys:
                    rest = []
                    for way in open_:
                        for branch, taken in split(way, compare("eq", value, const(value[1], key))):
                            if taken:
                                out += self.run(function, body, (values, branch, calls))
                            else:
                                rest.append(branch)
                    open_ = rest
            for way in open_:
                out += self.run(function, fields[2], (values, way, calls))
            return out
        if kind == "Block":
            out = []
            for status, after, value in self.run(function, fields[0], state):
                if status == "exit":
                    status, value = ("next", None) if value == 0 else ("exit", value - 1)
                out.append((status, after, value))
            return out
        if kind == "Exit":
            return [("exit", state, fields[0])]
        raise Refused(f"not supported: the MIR statement {kind}")


# The words.
def signed_field(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


class Code:
    """The functions of a linked image, with their words as the Mach-O file holds them."""

    def __init__(self, elf, data):
        loads, self.size, _, _ = holds.image_of(elf)
        segments, _ = holds.mach(data)
        self.data, self.offset = data, segments["__RTEXT"]["offset"]
        self.base = loads[1]["address"]
        self.names, self.starts = {}, {}
        table, count = holds.number(elf, 40, 8), holds.number(elf, 60, 2)
        for index in range(1, count):
            at = table + index * 64
            if holds.number(elf, at + 4, 4) != 2:
                continue
            start, length = holds.number(elf, at + 24, 8), holds.number(elf, at + 32, 8)
            strings = holds.number(elf, table + holds.number(elf, at + 40, 4) * 64 + 24, 8)
            for symbol in range(start, start + length, 24):
                if holds.number(elf, symbol + 4, 1) & 15 == 2:
                    first = strings + holds.number(elf, symbol, 4)
                    name = elf[first:elf.index(b"\0", first)].decode()
                    address = holds.number(elf, symbol + 8, 8)
                    self.names[address] = name
                    self.starts[name] = (address, holds.number(elf, symbol + 16, 8))

    def at(self, address):
        return self.offset + address - self.base

    def word(self, address):
        return holds.number(self.data, self.at(address), 4)

    def outcomes(self, name, signature, signatures):
        """Each path of the function `name`, as the MIR gives them."""
        if name not in self.starts:
            raise Refused("the image has no such function")
        start, size = self.starts[name]
        widths, result = signature
        if len([w for w in widths if w]) > 6:
            raise Refused("not supported: more than six arguments")
        registers = {i: var(f"x{i}-at-entry") for i in range(31)}
        registers.update({31: ("stack", 0), 29: var("caller-x29"), 30: var("return-address")})
        for i, _ in enumerate(w for w in widths if w):
            registers[i] = var(f"a{i}")
        done, work = [], [(start, registers, {}, None, frozenset(), ())]
        steps = 0
        while work:
            pc, registers, memory, flags, path, calls = work.pop()
            while True:
                steps += 1
                if steps > 4000:
                    raise Refused("not supported: a loop, or too many paths")
                if not start <= pc < start + size:
                    raise Refused(f"control leaves the function at {pc:#x}")
                w = self.word(pc)
                sf = w >> 31
                width = 64 if sf else 32
                rd, rn, rm = w & 31, w >> 5 & 31, w >> 16 & 31

                def read(n, stack=False):
                    value = registers[31] if n == 31 and stack else const(64, 0) if n == 31 else registers[n]
                    return value if value[0] == "stack" else trunc(value, width)

                def write(n, value, stack=False):
                    if n == 31 and not stack:
                        return
                    registers[n] = value if value[0] == "stack" else zext(value, 64)

                def number(value):
                    if value[0] == "stack":
                        raise Refused("not supported: arithmetic on a stack address")
                    return value

                nxt = pc + 4
                if w == 0xA9BF7BFD:  # stp x29, x30, [sp, #-16]!
                    sp = registers[31][1] - 16
                    registers[31] = ("stack", sp)
                    memory[sp], memory[sp + 8] = registers[29], registers[30]
                elif w == 0xA8C17BFD:  # ldp x29, x30, [sp], #16
                    sp = registers[31][1]
                    registers[29], registers[30] = memory.get(sp), memory.get(sp + 8)
                    registers[31] = ("stack", sp + 16)
                elif w == 0xD65F03C0:  # ret
                    if registers[31] != ("stack", 0) or registers[29] != var("caller-x29"):
                        raise Refused("ret with another stack or frame pointer than at entry")
                    if registers[30] != var("return-address"):
                        raise Refused("ret goes to another address than the caller's")
                    for n in range(19, 29):
                        if registers[n] != var(f"x{n}-at-entry"):
                            raise Refused(f"ret with x{n} changed")
                    done.append((path, calls, trunc(registers[9], result) if result else None))
                    break
                elif w == 0xEB1B013F and self.stack_check(pc):  # cmp x9, x27; b.ge; b _overflow
                    # Assumed: the stack has room. The other way only stops the program.
                    nxt = pc + 12
                elif w & 0x1F800000 == 0x11000000:  # add, sub, with a constant
                    amount = (w >> 10 & 0xFFF) << (12 if w >> 22 & 1 else 0)
                    subtract, sets = w >> 30 & 1, w >> 29 & 1
                    a = read(rn, stack=True)
                    if a[0] == "stack":
                        if sets or not sf:
                            raise Refused("not supported: flags of a stack address")
                        moved = a[1] - amount if subtract else a[1] + amount
                        if rd == 31 and moved % 16:
                            raise Refused("the stack pointer is moved to an address that isn't a multiple of 16")
                        write(rd, ("stack", moved), stack=True)
                    else:
                        b = const(width, amount)
                        if sets:
                            flags = ("sub", a, b) if subtract else None
                        write(rd, binary("sub" if subtract else "add", a, b), stack=not sets)
                elif w & 0x1F200000 == 0x0B000000 or w & 0x1F200000 == 0x0A000000:  # with a register
                    logical = w & 0x1F000000 == 0x0A000000
                    amount, kind = w >> 10 & 63, w >> 22 & 3
                    a, b = read(rn), number(read(rm))
                    if amount:
                        if kind == 3 or amount >= width:
                            raise Refused("not supported: a rotated operand")
                        b = binary(("shl", "lshr", "ashr")[kind], b, const(width, amount))
                    if logical:
                        if w >> 21 & 1:
                            raise Refused("not supported: an inverted operand")
                        opc = w >> 29 & 3
                        value = binary(("and", "or", "xor", "and")[opc], number(a), b)
                        if opc == 3:
                            flags = None
                        write(rd, value)
                    elif a[0] == "stack":
                        raise Refused("not supported: arithmetic on a stack address")
                    else:
                        subtract, sets = w >> 30 & 1, w >> 29 & 1
                        if sets:
                            flags = ("sub", a, b) if subtract else None
                        write(rd, binary("sub" if subtract else "add", a, b))
                elif w & 0x1F800000 == 0x12800000:  # movn, movz, movk
                    opc, shift, value = w >> 29 & 3, (w >> 21 & 3) * 16, w >> 5 & 0xFFFF
                    if opc == 2:
                        write(rd, const(width, value << shift))
                    elif opc == 0:
                        write(rd, const(width, ~(value << shift)))
                    elif opc == 3 and is_const(read(rd)):
                        write(rd, const(width, read(rd)[2] & ~(0xFFFF << shift) | value << shift))
                    else:
                        raise Refused("not supported: this move of a constant")
                elif w & 0x1F800000 == 0x13000000:  # bit fields
                    opc, immr, imms = w >> 29 & 3, w >> 16 & 63, w >> 10 & 63
                    if w >> 22 & 1 != sf or immr >= width or imms >= width:
                        raise Refused(f"not supported: the word {w:#010x} is no bit field instruction")
                    source = number(read(rn))
                    sizes = {7: 8, 15: 16, 31: 32}
                    if opc == 2 and immr == 0 and imms in sizes and sizes[imms] < width:
                        write(rd, zext(trunc(source, sizes[imms]), width))
                    elif opc == 0 and immr == 0 and imms in sizes and sizes[imms] < width:
                        write(rd, sext(trunc(source, sizes[imms]), width))
                    elif opc in (0, 2) and imms == width - 1:
                        write(rd, binary("lshr" if opc == 2 else "ashr", source, const(width, immr)))
                    elif opc == 2 and imms + 1 == immr:
                        write(rd, binary("shl", source, const(width, width - immr)))
                    elif opc == 1 and immr == 0 and sf:  # bfxil
                        write(rd, ("insert", 64, number(read(rd)), source, imms + 1))
                    else:
                        raise Refused("not supported: this bit field")
                elif w & 0x7FE0F000 == 0x1AC02000:  # lslv, lsrv, asrv
                    kind, amount = w >> 10 & 3, number(read(rm))
                    if kind == 3 or not is_const(amount):
                        raise Refused("not supported: a shift by an amount that isn't a constant")
                    write(rd, binary(("shl", "lshr", "ashr")[kind], number(read(rn)),
                                     const(width, amount[2] % width)))
                elif w & 0x7FE08000 == 0x1B000000:  # madd
                    product = binary("mul", number(read(rn)), number(read(rm)))
                    write(rd, binary("add", number(read(w >> 10 & 31)), product))
                elif w & 0x7FE00800 == 0x1A800000:  # csel, csinc
                    predicate = condition(flags, w >> 12 & 15)
                    yes = number(read(rn))
                    no = number(read(rm))
                    increment = w >> 10 & 1
                    if rn == 31 and rm == 31 and increment:  # cset
                        write(rd, zext(negate(predicate), width))
                    else:
                        for way, taken in split(path, predicate)[1:]:
                            other = dict(registers)
                            value = yes if taken else binary("add", no, const(width, increment))
                            other[rd] = zext(value, 64)
                            work.append((nxt, other, dict(memory), flags, way, calls))
                        path, taken = split(path, predicate)[0]
                        write(rd, yes if taken else binary("add", no, const(width, increment)))
                elif w & 0xFFE00C00 in (0xF8000000, 0xF8400000):  # stur, ldur of 64 bits
                    base = read(rn, stack=True) if rn == 31 else registers[rn]
                    if base[0] != "stack":
                        raise Refused("not supported: a load or store that isn't in the own frame")
                    at = base[1] + signed_field(w >> 12 & 0x1FF, 9)
                    if at % 8 or not registers[31][1] <= at < -16:
                        raise Refused("a load or store outside the own frame")
                    if w >> 22 & 1:
                        if at not in memory:
                            raise Refused("a load from a slot that holds nothing")
                        if rd != 31:
                            registers[rd] = memory[at]
                    else:
                        memory[at] = const(64, 0) if rd == 31 else registers[rd]
                elif w & 0xFF000010 == 0x54000000:  # b.cond
                    target = pc + 4 * signed_field(w >> 5 & 0x7FFFF, 19)
                    ways = split(path, condition(flags, w & 15))
                    for way, taken in ways[1:]:
                        work.append((target if taken else nxt, dict(registers), dict(memory), flags, way, calls))
                    path, taken = ways[0]
                    nxt = target if taken else nxt
                elif w & 0x7E000000 == 0x34000000:  # cbz, cbnz
                    value = number(read(rd))
                    target = pc + 4 * signed_field(w >> 5 & 0x7FFFF, 19)
                    zero = compare("eq", value, const(width, 0))
                    ways = split(path, negate(zero) if w >> 24 & 1 else zero)
                    for way, taken in ways[1:]:
                        work.append((target if taken else nxt, dict(registers), dict(memory), flags, way, calls))
                    path, taken = ways[0]
                    nxt = target if taken else nxt
                elif w >> 26 == 0b000101:  # b
                    nxt = pc + 4 * signed_field(w & 0x3FFFFFF, 26)
                elif w >> 26 == 0b100101:  # bl
                    target = pc + 4 * signed_field(w & 0x3FFFFFF, 26)
                    callee = self.names.get(target)
                    if callee not in signatures:
                        raise Refused(f"a call to {callee or hex(target)}, which the MIR doesn't call")
                    parameters, answer = signatures[callee]
                    passed = tuple(trunc(registers[i], w_)
                                   for i, w_ in enumerate(w_ for w_ in parameters if w_))
                    calls = calls + ((callee, passed),)
                    if callee == NEVER_RETURNS:
                        done.append((path, calls, None))
                        break
                    # The callee may change every register but x19 to x29. Its result is in x9.
                    for n in [*range(19), 30]:
                        registers[n] = var(f"lost-{n}-{len(calls)}")
                    registers[9] = var(f"ret{len(calls) - 1}")
                    flags = None
                else:
                    raise Refused(f"not supported: the word {w:#010x} at {pc:#x}")
                pc = nxt
        return done

    def stack_check(self, pc):
        branch, stop = self.word(pc + 4), self.word(pc + 8)
        target = pc + 8 + 4 * signed_field(stop & 0x3FFFFFF, 26)
        return branch == 0x5400004A and stop >> 26 == 0b000101 and self.names.get(target) == "_overflow"


def condition(flags, code):
    if flags is None:
        raise Refused("not supported: a condition on the flags of this instruction")
    _, a, b = flags
    name, signed = {0: ("Eq", False), 1: ("Ne", False), 2: ("Ge", False), 3: ("Lt", False),
                    8: ("Gt", False), 9: ("Le", False), 10: ("Ge", True), 11: ("Lt", True),
                    12: ("Gt", True), 13: ("Le", True)}.get(code, (None, None))
    if name is None:
        raise Refused(f"not supported: condition code {code}")
    return relation(name, signed, a, b)


def text(outcome):
    path, calls, result = outcome
    return f"when {sorted(path, key=repr)}, calls {calls}, gives {result}"


def validate(code, mir):
    """Checks every function of the program's crate and every function that those call."""
    by_name = {f["name"]: f for f in mir.functions.values()}
    wanted = sorted(n for n in by_name if n.startswith("app::"))
    checked, assumed = {}, set()
    while wanted:
        name = wanted.pop(0)
        if name in checked:
            continue
        try:
            function = by_name[name]
            expected = mir.outcomes(function)
            signatures = {called: mir.signature(by_name[called])
                          for _, calls, _ in expected for called, _ in calls}
            found = code.outcomes(name, mir.signature(function), signatures)
            if sorted(map(text, expected)) != sorted(map(text, found)):
                only_mir = sorted(set(map(text, expected)) - set(map(text, found)))
                only_code = sorted(set(map(text, found)) - set(map(text, expected)))
                raise Refused(f"the code and the MIR differ\n  MIR: {only_mir}\n  code: {only_code}")
        except Refused as reason:
            raise Refused(f"{name}: {reason}") from None
        checked[name] = len(expected)
        for called in signatures:
            (assumed.add if called in ASSUMED else wanted.append)(called)
    return checked, assumed


def evaluate(mir, name, arguments, calls_left=1000):
    """The exit byte that the MIR gives: runs it on constants, one function inside the other."""
    by_name = {f["name"]: f for f in mir.functions.values()}

    def run(name, arguments):
        nonlocal calls_left
        outcomes = mir.outcomes(by_name[name], arguments)
        # On constants each condition folds, but a call's result is a name until the call is run.
        known = {}
        while True:
            live = [outcome for outcome in outcomes
                    if all(not is_const(f) or f[2] == v for p, v in outcome[0] for f in [folded(p, known)])]
            calls = live[0][1]
            index = len(known)
            if any(calls[:index + 1] != other[1][:index + 1] for other in live):
                raise Refused(f"{name}: the MIR's paths don't agree on a call")
            if index == len(calls):
                break
            called, passed = calls[index]
            values = [folded(p, known) for p in passed]
            if called == NEVER_RETURNS:
                raise Exit(values[0][2] & 0xFF)
            calls_left -= 1
            if calls_left < 0:
                raise Refused("too many calls to evaluate")
            known[f"ret{index}"] = None if called in ASSUMED else run(called, values)
        if len(live) != 1:
            raise Refused(f"{name}: the MIR doesn't decide its path")
        result = live[0][2]
        return None if result is None else folded(result, known)

    try:
        run(name, [])
    except Exit as stop:
        return stop.args[0]
    raise Refused(f"{name}: the MIR doesn't exit")


class Exit(Exception):
    pass


def folded(term, known):
    """The term with the known results of calls put in."""
    op = term[0]
    if op == "const":
        return term
    if op == "var":
        value = known.get(term[2])
        return term if value is None else zext(value, 64)
    parts = [folded(t, known) if isinstance(t, tuple) else t for t in term[2:]]
    if op == "trunc":
        return trunc(parts[0], term[1])
    if op == "zext":
        return zext(parts[0], term[1])
    if op == "sext":
        return sext(parts[0], term[1])
    if op == "not":
        return negate(parts[0])
    if op in ("eq", "ult", "slt"):
        return compare(op, *parts)
    if op == "insert":
        return ("insert", term[1], *parts)
    return binary(op, *parts)


# Building the inputs.
def quiet(command, cwd):
    done = subprocess.run(list(map(str, command)), cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{Path(str(command[0])).name} failed:\n{done.stderr[-3000:]}")
    return done.stdout


def printer(prefix, work):
    """Builds `mir-text` from dump/main.rt and the compiler's crates of this checkout."""
    import shutil

    compiler = ROOT / "rattle/compiler"
    crates = [("std_lemmas", "lemmas/std", "std"), ("goal_lemmas", "lemmas/goals", "std_lemmas std"),
              ("limits", "limits", "goal_lemmas std"), ("stack", "base/stack", "goal_lemmas limits std"),
              ("base", "base", "goal_lemmas std_lemmas limits std"),
              ("encoding", "encoding", "base goal_lemmas std_lemmas limits std"),
              ("mir", "mir", "base stack encoding goal_lemmas std_lemmas limits std"),
              ("layout", "backend/abi/layout", "base stack mir goal_lemmas std_lemmas limits std")]
    lines = []
    for name, path, below in crates:
        shutil.copytree(compiler / path / "src", work / name / "src")
        lines.append(f"{name} {name}/src/lib.rt {below}")
    shutil.copytree(HERE / "dump", work / "dump")
    lines.append(f"mir_text dump/main.rt {' '.join(c[0] for c in crates)} std")
    (work / "mir-text.crates").write_text("\n".join(lines) + "\n")
    quiet([prefix / "bin/rattle-mac", work / "mir-text.crates", "-o", work / "mir-text",
           *unproved.words(prefix)], work)
    return work / "mir-text"


class Kit:
    def __init__(self, prefix, work):
        self.prefix, self.work = prefix, work
        self.host = prefix / "bin/rattle-host"
        (work / "printer").mkdir()
        self.printer = printer(prefix, work / "printer")
        self.below = []
        for name, deps in cross.LIBRARY.items():
            source = prefix / "share/rattle/library" / name / "src/lib.rt"
            words = [w for d in deps for w in ("--interface", f"{d}.interface",
                                               "--codegen-interface", f"{d}.rtc")]
            self.step("interface", name, f"{name}.interface", source, *words,
                      "--codegen-output", f"{name}.rtc")
            self.step("mir", name, f"{name}.mir", source, *words)
            self.below.append(f"{name}.mir")

    def step(self, step, name, output, *words):
        quiet([self.host, step, "--crate-name", name, "--output", output, "--library-crates",
               ",".join(cross.LIBRARY), *words], self.work)

    def mir(self, label, source):
        words = [w for d in cross.LIBRARY for w in ("--interface", f"{d}.interface",
                                                     "--codegen-interface", f"{d}.rtc")]
        self.step("mir", "app", f"{label}.mir", source, *words)
        printed = quiet([self.printer, *self.below, f"{label}.mir"], self.work)
        return Mir(read_mir(printed))

    def build(self, source):
        folder = self.work / "build"
        folder.mkdir()
        return holds.build(self.prefix, source, folder)


def refused(code, mir, expected, label):
    try:
        validate(code, mir)
    except Refused as reason:
        first = str(reason).splitlines()[0]
        if not first.startswith(expected):
            raise SystemExit(f"control {label}: refused for another reason: {reason}")
        print(f"control refused, {label}: {first}")
        return
    raise SystemExit(f"control {label}: accepted")


def patched(code, name, find, make, label):
    """The code with the first word of `name` that `find` picks changed by `make`."""
    import copy

    start, size = code.starts[name]
    for address in range(start, start + size, 4):
        word = code.word(address)
        if find(word):
            other = copy.copy(code)
            at = code.at(address)
            other.data = code.data[:at] + make(word, address).to_bytes(4, "little") + code.data[at + 4:]
            return other
    raise SystemExit(f"control {label}: {name} has no word to change")


def calls_controls(code):
    """What --controls changes in calls.rt's program."""
    bl = lambda w: w >> 26 == 0b100101
    return [
        ("app::mix", lambda w: w & 0xFF200000 == 0xCA000000, lambda w, a: w ^ 0x60000000 ^ 0x40000000,
         "eor made orr"),
        ("app::bigger", lambda w: w == 0x9A9F97F0, lambda w, a: w ^ 0x1000, "condition hi made hs"),
        ("app::bigger", lambda w: w == 0xEB10013F, lambda w, a: w & 0x7FFFFFFF, "comparison made 32 bits wide"),
        ("app::add", bl, lambda w, a: 0x94000000 | ((code.starts["app::mix"][0] - a) // 4 & 0x3FFFFFF),
         "another bl target"),
        ("app::main", bl, lambda w, a: w + 1, "bl past a function's start"),
        ("app::add", lambda w: w == 0xA8C17BFD, lambda w, a: 0x910043FF, "saved frame and return address not restored"),
    ], ("app::mix", "(a ^ b) << 3", "(a ^ b) << 4")


def chain_controls(code):
    """The same for chain.rt: the calls of `main`, their return and the value kept between them."""
    bl = lambda w: w >> 26 == 0b100101
    start = lambda name: code.starts[name][0]
    to = lambda name: lambda w, a: 0x94000000 | ((start(name) - a) // 4 & 0x3FFFFFF)
    stored = lambda w: w & 0xFFC00C1F == 0xF8000009 and w >> 5 & 31 == 29
    # The first call of `triple`: the word that follows the constant 40.
    first = next(a for a in range(start("app::main"), sum(code.starts["app::main"]), 4)
                 if bl(code.word(a)) and code.word(a - 4) == 0xD2800500)
    call = code.word(first)
    return [
        ("app::main", lambda w: w == call, to("app::minus"), "another target of a call"),
        ("app::main", lambda w: w == call, lambda w, a: w & 0x7FFFFFFF, "a call that gives no return address"),
        ("app::main", stored, lambda w, a: w - (8 << 12), "the result kept in another slot"),
        ("app::triple", lambda w: w == 0xA8C17BFD, lambda w, a: 0x910043FF, "return address not restored"),
    ], ("app::main", "triple(2)", "triple(3)")


def controls(kit, code, mir, source):
    chosen = chain_controls if "app::minus" in code.starts else calls_controls
    changes, (changed_name, before, after) = chosen(code)
    for name, find, make, label in changes:
        refused(patched(code, name, find, make, label), mir, f"{name}:", label)
    changed = source.read_text().replace(before, after)
    if changed == source.read_text():
        raise SystemExit("control: the source has no expression to change")
    (kit.work / "changed.rt").write_text(changed)
    refused(code, kit.mir("changed", kit.work / "changed.rt"), f"{changed_name}:", "MIR of a changed source")


def main():
    arguments = [a for a in sys.argv[1:] if a != "--controls"]
    if len(arguments) != 2:
        raise SystemExit(__doc__)
    prefix, source = (Path(a).resolve() for a in arguments)
    with tempfile.TemporaryDirectory(prefix="validate-") as folder:
        work = Path(folder).resolve()
        kit = Kit(prefix, work)
        elf, data = kit.build(source)
        program = work / "build/program"
        quiet(["/usr/bin/codesign", "--verify", "--strict", program], work)
        holds.check(elf, data)
        mir = kit.mir("app", source)
        code = Code(elf, data)
        try:
            checked, assumed = validate(code, mir)
            expected = evaluate(mir, "app::main", [])
        except Refused as reason:
            raise SystemExit(f"refused: {reason}")
        status = subprocess.run([str(program)], stdin=subprocess.DEVNULL, timeout=60).returncode
        if status != expected:
            raise SystemExit(f"refused: the MIR gives exit byte {expected}, the program {status}")
        record = {"program_sha256": hashlib.sha256(data).hexdigest(),
                  "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                  "codesign": "verified", "macos": platform.mac_ver()[0],
                  "paths_of_checked_functions": checked, "assumed_calls": sorted(assumed),
                  "assumed": "the stack check at each entry passes", "exit_byte": status}
        print(json.dumps(record, indent=2))
        if "--controls" in sys.argv:
            controls(kit, code, mir, source)


if __name__ == "__main__":
    main()
