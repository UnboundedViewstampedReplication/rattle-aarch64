#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Accounts for every byte of the code of a linked Linux program, at baseline and O3.

  check.py KIT CONTAINER THERE [--record FILE] [--controls]

KIT is an installed Mac package with the hosted compiler, CONTAINER a running ARM64 Linux container, THERE
a new folder in it, where each linked file also has to run. Each function of the linked file, and each gap
between functions, is one range. A range is `checked` when every path of the function's MIR and of its
words in the file has the same branch conditions, calls and result (../validate, a checking tool, not a
proof). It is `refused` when they differ. Every other range is listed with the reason. The ranges have to
add up to the size of the code. Exit status 0 says that the list is complete, that nothing is refused and
that both programs ran; it doesn't say that the file is checked.
"""
import argparse
import copy
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent / "validate"), str(ROOT / "linux-arm64/static-cross")]
import validate  # noqa: E402
from build import build  # noqa: E402
from validate import ASSUMED, Refused, const, text, trunc, zext  # noqa: E402

LEVELS = ("baseline", "O3")
SAID, STATUS = "total: 83\n", 83
LIBRARIES = ("core", "os", "access", "heap", "global", "alloc", "std")


class Inlining(validate.Mir):
    """The MIR, with every call that the words don't make run in place."""

    def __init__(self, functions, kept):
        super().__init__(functions)
        self.kept, self.depth = kept, 0

    def step(self, function, statement, state):
        kind, fields = statement
        if kind == "Call" and fields[1][0] == "Function" and not fields[1][1][1]:
            callee = self.functions.get(fields[1][1][0][1]["hash"])
            if callee and callee["name"] not in self.kept | ASSUMED and callee["generics"] == 0:
                target, _, operands = fields
                values, path, calls = state
                widths, _ = self.signature(callee)
                passed = {i: self.operand(values, o) for i, (o, w) in enumerate(zip(operands, widths)) if w}
                if self.depth == 8:
                    raise Refused("not supported: calls too deep to run in place")
                self.depth += 1
                out = []
                for status, (_, way, made), value in self.run(callee, callee["body"], (passed, path, calls)):
                    if status == "stop":
                        out.append(("stop", (values, way, made), None))
                    elif status == "return":
                        out.append(("next", ({**values, target: value}, way, made), None))
                    else:
                        raise Refused("MIR runs off the end of a function")
                self.depth -= 1
                return out
        return super().step(function, statement, state)


class Linked(validate.Code):
    """The code of a linked ELF file."""

    def __init__(self, data):
        self.data = data
        table, count = struct.unpack_from("<Q", data, 40)[0], struct.unpack_from("<H", data, 60)[0]
        sections = [struct.unpack_from("<IIQQQQIIQQ", data, table + i * 64) for i in range(count)]
        code = [s for s in sections if s[1] == 1 and s[2] & 4]
        if len(code) != 1:
            raise SystemExit(f"the file has {len(code)} sections of code, not one")
        _, _, _, self.base, self.offset, self.size, *_ = code[0]
        self.names, self.starts = {}, {}
        for _, kind, _, _, at, length, strings, *_ in sections:
            if kind != 2:
                continue
            for symbol in range(at, at + length, 24):
                name, info, _, _, address, size = struct.unpack_from("<IBBHQQ", data, symbol)
                if info & 15 == 2 and size and self.base <= address < self.base + self.size:
                    first = sections[strings][4] + name
                    label = data[first:data.index(b"\0", first)].decode()
                    self.names[address] = label
                    self.starts[label] = (address, size)

    def ranges(self):
        """(start, size, name) of each function, and of each gap with the name None."""
        out, at = [], self.base
        for address, name in sorted(self.names.items()):
            if address < at:
                raise SystemExit(f"{name} overlaps the function before it")
            if address > at:
                out.append((at, address - at, None))
            size = self.starts[name][1]
            out.append((address, size, name))
            at = address + size
        if at < self.base + self.size:
            out.append((at, self.base + self.size - at, None))
        return out

    def calls_from(self, name):
        start, size = self.starts[name]
        found = set()
        for address in range(start, start + size, 4):
            word = self.word(address)
            if word >> 26 == 0b100101:
                found.add(self.names.get(address + 4 * validate.signed_field(word & 0x3FFFFFF, 26)))
        return found


def narrow(term):
    """The same value with each operation on widened values done before the widening. So `8 bits or, then
    widened` and `both widened, then 64 bits or` become one term. Each rule holds for all values."""
    if not isinstance(term, tuple) or term[0] in ("const", "var"):
        return term
    op, width = term[0], term[1]
    parts = [narrow(t) if isinstance(t, tuple) else t for t in term[2:]]
    if op in ("or", "and", "xor", "lshr", "eq", "ult"):
        a, b = parts
        inner = [t[2][1] for t in parts if t[0] == "zext"]
        if inner:
            small = max(inner)
            if all(t[0] == "zext" or t[0] == "const" and t[2] < 1 << small for t in parts):
                a, b = (const(small, t[2]) if t[0] == "const" else zext(t[2], small) for t in parts)
                if op in ("eq", "ult"):
                    return validate.compare(op, a, b)
                return zext(validate.binary(op, a, b), width)
        return validate.compare(op, a, b) if op in ("eq", "ult") else validate.binary(op, a, b)
    if op == "zext":
        return zext(parts[0], width)
    if op == "trunc":
        return trunc(parts[0], width)
    if op == "not":
        return validate.negate(parts[0])
    if op in ("add", "sub", "mul", "shl", "ashr"):
        return validate.binary(op, *parts)
    return (op, width, *parts)


def shown(outcome):
    path, calls, result = outcome
    path = {(narrow(p), taken) for p, taken in path}
    calls = tuple((name, tuple(map(narrow, passed))) for name, passed in calls)
    return text((path, calls, None if result is None else narrow(result)))


def one(code, functions, name):
    """(status, detail) of the function `name`."""
    by_name = {f["name"]: f for f in functions.values()}
    if name not in by_name:
        return "not supported", "no MIR: the compiler's own routine or a copy of a generic one"
    try:
        mir = Inlining(functions, code.calls_from(name))
        function = by_name[name]
        expected = mir.outcomes(function)
        signatures = {called: mir.signature(by_name[called]) for _, calls, _ in expected for called, _ in calls}
        found = code.outcomes(name, mir.signature(function), signatures)
    except Refused as reason:
        reason = str(reason).splitlines()[0]
        return "not supported", reason.removeprefix("not supported: ")
    except (KeyError, IndexError, TypeError, ValueError) as error:
        return "not supported", f"the script can't read it ({type(error).__name__})"
    if sorted(map(shown, expected)) != sorted(map(shown, found)):
        return "refused", "the paths of the MIR and of the words aren't the same"
    return "checked", f"{len(expected)} paths"


def inventory(code, functions, crate):
    rows = []
    for start, size, name in code.ranges():
        if name is None:
            words = {code.word(a) for a in range(start, start + size, 4)}
            status = ("padding", "zeros or no-ops") if words <= {0, 0xD503201F} else ("unnamed", "code with no name")
            rows.append(("gap", start, size, "-", *status))
            continue
        kind = ("application" if name.startswith(crate + "::")
                else "library" if name.split("::")[0] in LIBRARIES else "runtime")
        rows.append((kind, start, size, name, *one(code, functions, name)))
    total = sum(r[2] for r in rows)
    if total != code.size:
        raise SystemExit(f"the ranges add up to {total} bytes, the code has {code.size}")
    return rows


def summary(level, rows, size):
    """The coverage: functions and bytes of each kind, then the gaps between functions."""
    def part(mine, status):
        found = [r for r in mine if r[4] == status]
        return f"{status} {len(found)} ({sum(r[2] for r in found)} bytes)"

    print(f"{level}: {size} bytes of code")
    for kind in ("application", "library", "runtime"):
        mine = [r for r in rows if r[0] == kind]
        print(f"  {kind}: {len(mine)} functions, {sum(r[2] for r in mine)} bytes: "
              + ", ".join(part(mine, s) for s in ("checked", "refused", "not supported")))
    gaps = [r for r in rows if r[0] == "gap"]
    print(f"  between functions: {len(gaps)} gaps, {sum(r[2] for r in gaps)} bytes: "
          + ", ".join(part(gaps, s) for s in ("padding", "unnamed")))


def ran(program, container, there):
    """Runs the linked file on ARM64 Linux; its status and output."""
    def docker(*words, data=None):
        return subprocess.run(["docker", "exec", "-i", container, *words], input=data, capture_output=True,
                              timeout=120)

    place = f"{there}/{program.name}"
    if docker("sh", "-c", f"cat > {place} && chmod +x {place}", data=program.read_bytes()).returncode:
        raise SystemExit(f"the container doesn't take {program.name}")
    done = docker(place)
    if done.returncode != STATUS or done.stdout.decode() != SAID:
        raise SystemExit(f"{program.name} ended with {done.returncode} and printed {done.stdout!r}, "
                         f"not {STATUS} and {SAID!r}")
    return done.returncode, done.stdout.decode()


def controls(code, functions, crate, rows):
    checked = [r for r in rows if r[4] == "checked" and r[0] == "application"]
    if not checked:
        raise SystemExit("control: nothing is checked")
    name = f"{crate}::mix"
    start, size = code.starts[name]
    for address in range(start, start + size, 4):
        word = code.word(address)
        if word & 0xFF200000 == 0xCA000000:  # eor made ands
            other = copy.copy(code)
            at = code.at(address)
            other.data = code.data[:at] + (word ^ 0x20000000).to_bytes(4, "little") + code.data[at + 4:]
            break
    else:
        raise SystemExit(f"control: {name} has no exclusive or")
    status = one(other, functions, name)
    if status[0] == "checked":
        raise SystemExit("control: the changed word is accepted")
    print(f"control refused, one changed word: {name}: {status[0]}")
    missing = copy.copy(code)
    missing.names = {a: n for a, n in code.names.items() if n != name}
    gaps = [r for r in inventory(missing, functions, crate) if r[4] == "unnamed" and r[1] <= start < r[1] + r[2]]
    if not gaps:
        raise SystemExit("control: a dropped name isn't listed")
    print(f"control listed, a dropped name: {gaps[0][2]} unnamed bytes")
    short = copy.copy(code)
    short.ranges = lambda: code.ranges()[1:]
    try:
        inventory(short, functions, crate)
    except SystemExit as reason:
        print(f"control refused, a range left out: {reason}")
    else:
        raise SystemExit("control: a range left out is accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kit", type=Path)
    parser.add_argument("container")
    parser.add_argument("there")
    parser.add_argument("--record", type=Path, help="write one line for each range to this file")
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    prefix, source, crate = args.kit.resolve(), HERE / "app.rt", "app"
    lines, runs, refused = ["level\tkind\taddress\tbytes\tfunction\tstatus\tdetail"], [], 0
    if subprocess.run(["docker", "exec", args.container, "mkdir", args.there]).returncode:
        raise SystemExit(f"{args.there} is not a new folder in the container")
    with tempfile.TemporaryDirectory(prefix="linked-") as folder:
        work = Path(folder).resolve()
        kit = validate.Kit(prefix, work)
        app = kit.mir("app", source)
        for level in LEVELS:
            program = work / f"program-{level}"
            build(prefix, source, program, level)
            code = Linked(program.read_bytes())
            rows = inventory(code, app.functions, crate)
            summary(level, rows, code.size)
            status, said = ran(program, args.container, args.there)
            digest = hashlib.sha256(program.read_bytes()).hexdigest()
            runs.append(f"# {level}: ran on ARM64 Linux, status {status}, output {said!r}, file SHA-256 {digest}")
            print(f"  the file ran on ARM64 Linux: status {status}, output {said!r}")
            lines += ["\t".join(map(str, (level, r[0], hex(r[1]), *r[2:]))) for r in rows]
            for r in rows:
                if r[4] == "refused":
                    refused += 1
                    print(f"  refused: {r[3]} at {r[1]:#x}, {r[2]} bytes")
            if args.controls and level == "baseline":
                controls(code, app.functions, crate, rows)
    if args.record:
        args.record.write_text("\n".join(runs + lines) + "\n")
    if refused:
        raise SystemExit(f"{refused} ranges are refused")
    print("the inventory is complete and nothing is refused; most ranges are not checked")


if __name__ == "__main__":
    main()
