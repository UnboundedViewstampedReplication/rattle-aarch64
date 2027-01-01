# SPDX-License-Identifier: Apache-2.0
"""What a Mac program's gate keeps of the registers, read symbolically from the linked program.

Every register starts as a name. The check runs the instructions of each stub and of the gate on
those names, lets the C functions overwrite all that the procedure call standard lets them, and
compares what is there when the program goes on."""

import re
import struct

import common
import empty
import hosted

X = [f"x{i}" for i in range(31)]
V = [f"v{i}" for i in range(32)]
# What a system call keeps on Linux and the gate doesn't: scratch at every call, and macOS's own.
NOT_KEPT = ("x16", "x17", "x18")
FRAME_X, FRAME_NZCV, FRAME_SP, FRAME_BACK, FRAME_V, FRAME_C_STACK = 0, 128, 144, 152, 160, 672
IDENTITY = {172: "_getpid", 173: "_getppid", 174: "_getuid", 175: "_geteuid",
            176: "_getgid", 177: "_getegid"}


def listing(program):
    """{address: (mnemonic, operands)} of the code, and {name: address} of the symbols."""
    text = common.run("xcrun", "llvm-objdump", "-d", "--no-show-raw-insn", program)
    code, names = {}, {}
    for line in text.splitlines():
        label = re.match(r"^([0-9a-f]+) <(\w+)>:$", line)
        hit = re.match(r"^\s*([0-9a-f]+):\s+(\S+)\s*(.*?)\s*(?:;.*)?$", line)
        if label:
            names[label[2]] = int(label[1], 16)
        elif hit:
            code[int(hit[1], 16)] = (hit[2], hit[3])
    return code, names


def operands(text):
    """The operands: registers and numbers as words, an address as ("at", register, offset)."""
    found = []
    for part in re.findall(r"\[[^\]]*\]|[^,\s]+(?: <[^>]*>)?", text):
        if part.startswith("["):
            inside = [p.strip() for p in part[1:-1].split(",")]
            common.need(len(inside) < 3, f"an address this check can't read: {part}")
            found.append(("at", inside[0], inside[1] if len(inside) > 1 else "#0"))
        else:
            found.append(part.split()[0])
    return found


def number(word):
    return int(word.lstrip("#"), 0)


class Machine:
    """Registers and the thread's frame, whose address is the value ("frame", 0)."""

    def __init__(self, code, names, registers, frame):
        self.code, self.names = code, names
        self.r, self.frame = dict(registers), dict(frame)
        self.stubs = {}  # for calls into the stubs of imports

    def get(self, name):
        if name == "xzr":
            return 0
        if name.startswith("w"):
            return ("low32", self.r["x" + name[1:]])
        if name.startswith(("q", "d")):
            return self.r["v" + name[1:]]
        return self.r[name]

    def set(self, name, value):
        if name.startswith("w"):
            self.r["x" + name[1:]] = value
        elif name.startswith("q"):
            self.r["v" + name[1:]] = value
        else:
            self.r[name] = value

    def place(self, at):
        _, register, offset = at
        base = self.get(register)
        common.need(isinstance(base, tuple) and base[0] == "frame",
                    f"memory outside the thread's frame, through {register} = {base}")
        return base[1] + number(offset)

    def access(self, mnemonic, words):
        first = 1 if mnemonic in ("ldr", "str") else 2
        registers, at = words[:first], words[first]
        common.need(len(words) == first + 1, f"{mnemonic} {words}: a moving address")
        if isinstance(at, tuple) and at[1] == "x17" and self.r["x17"] == "globals":
            self.set(registers[0], "key")  # the slot of the thread's frame
            return
        if isinstance(at, tuple) and self.r.get(at[1]) == "thread" and self.get(at[2]) == "key":
            self.set(registers[0], ("frame", 0))
            return
        offset = self.place(at)
        size = 16 if registers[0].startswith("q") else 8
        for i, register in enumerate(registers):
            slot = offset + size * i
            if mnemonic.startswith("l"):
                common.need(slot in self.frame, f"a read of frame offset {slot}, never written")
                self.set(register, self.frame[slot])
            else:
                self.frame[slot] = self.get(register)

    def call(self, target):
        """A C function: it may overwrite what the standard lets it, and keeps the rest."""
        called = self.names.get(target, self.stubs.get(target))
        common.need(called in ["_rat_linux_call", *IDENTITY.values()], f"a call of {called}")
        stack = self.r["sp"]
        common.need(stack == "c stack", f"the C function runs on {stack}")
        if called == "_rat_linux_call":  # the arguments and the number are where C reads them
            common.need(self.r["x0"] == ("frame", 0), f"the C function gets {self.r['x0']}")
            for i in range(9):
                wanted = "number" if i == 8 else f"x{i}"
                common.need(self.frame.get(FRAME_X + 8 * i) == wanted,
                            f"argument x{i} is {self.frame.get(FRAME_X + 8 * i)} for C")
        for i in [*range(19), 30]:
            self.r[f"x{i}"] = f"lost x{i}"
        for i in range(32):
            self.r[f"v{i}"] = f"lost v{i}" if not 8 <= i < 16 else f"half of v{i} lost"
        self.r["nzcv"] = "lost flags"
        if called == "_rat_linux_call":
            self.frame[FRAME_X] = "result"  # the one thing that it writes in the frame
        else:
            self.r["x0"] = "result"
        return called

    def step(self, at, called):
        """The address after the instruction at `at`, or None once the program goes on."""
        common.need(at in self.code, f"no instruction at {at:#x}")
        mnemonic, text = self.code[at]
        words = operands(text)
        if mnemonic in ("ldr", "str", "ldp", "stp"):
            self.access(mnemonic, words)
        elif mnemonic == "mrs":
            self.set(words[0], "thread" if words[1] == "TPIDRRO_EL0" else self.r["nzcv"])
        elif mnemonic == "msr":
            self.r["nzcv"] = self.get(words[1])
        elif mnemonic == "adrp":
            self.set(words[0], "globals")
        elif mnemonic == "and":
            common.need(self.get(words[1]) == "thread", f"and of {words}")
            self.set(words[0], "thread")
        elif mnemonic == "mov":
            value = words[1]
            value = number(value) if value.startswith("#") else self.get(value)
            if words[0].startswith("w"):
                value = ("low32", value[1] if isinstance(value, tuple) else value)
            self.set(words[0], value)
        elif mnemonic == "add":
            base, value = self.get(words[1]), number(words[2])
            if base == "globals":
                self.set(words[0], "back")  # the stub's place to go on
            else:
                common.need(isinstance(base, tuple) and base[0] == "frame", f"add to {base}")
                self.set(words[0], ("frame", base[1] + value))
        elif mnemonic == "nop":
            pass
        elif mnemonic == "cmp":
            self.compared = (self.get(words[0]), number(words[1]))
            self.r["nzcv"] = "compared"
        elif mnemonic == "b.eq":
            value, wanted = self.compared
            common.need(value == "number", f"a branch on {value}")
            if wanted == called:
                return int(words[0], 16)
        elif mnemonic == "bl":
            self.call(int(words[0], 16))
        elif mnemonic == "b":
            return int(words[0], 16)
        elif mnemonic == "br":
            common.need(self.get(words[0]) == "back", f"goes on at {self.get(words[0])}")
            return None
        else:
            raise common.Failed(f"an instruction this check doesn't know: {mnemonic} {text}")
        return at + 4

    def run(self, at, called=0, until=None):
        for _ in range(500):
            if at == until:
                return at
            at = self.step(at, called)
            if at is None:
                return None
        raise common.Failed("the gate doesn't end")


def start():
    registers = {name: name for name in X + V + ["sp", "nzcv"]}
    registers["x8"] = "number"
    return registers


def differences(registers, wanted):
    return [f"{name} is {registers[name]}" for name in wanted
            if registers[name] != wanted[name]]


def after_call(machine, stub, called):
    """What differs from a Linux system call when the program goes on."""
    machine.r.update(start())
    machine.frame = {FRAME_C_STACK: "c stack"}
    machine.run(stub, called)
    result = ("low32", "result") if called in IDENTITY else "result"
    wanted = dict(start(), x0=result)
    for name in NOT_KEPT:
        del wanted[name]
    return differences(machine.r, wanted)


def child(code, names, stubs, resume, stub):
    """What differs from the parent when a new thread goes on."""
    parent = Machine(code, names, start(), {FRAME_C_STACK: "c stack"})
    parent.stubs = stubs
    at = stub
    while parent.code[at][0] != "bl":
        at = parent.step(at, 0)
    frame = dict(parent.frame)
    frame[FRAME_SP] = "x1"  # spawn gives the child the stack that x1 names
    machine = Machine(code, names, {name: f"child {name}" for name in X + V + ["sp", "nzcv"]},
                      frame)
    machine.r["x0"] = ("frame", 0)
    machine.run(resume)
    wanted = dict(start(), x0=0, sp="x1", x8="number")
    for name in NOT_KEPT:
        del wanted[name]
    return differences(machine.r, wanted)


def examine(program):
    """The faults of every stub of a program, and of the new thread's way through."""
    code, names = listing(program)
    stubs = sorted(a for a, (m, o) in code.items()
                   if m == "mrs" and o == "x16, TPIDRRO_EL0" and code.get(a + 20) == (
                       "str", "x0, [x16]"))
    common.need(stubs, f"{program.name}: no stub")
    gates = {int(code[a + 36][1].split()[0], 16) for a in stubs}
    common.need(len(gates) == 1, f"{program.name}: the stubs go to {len(gates)} places")
    # The imports' own stubs, by the name that dyld binds there.
    imports, inside = {}, False
    for line in common.run("xcrun", "otool", "-Iv", program).splitlines():
        if line.startswith("Indirect symbols for"):
            inside = "__stubs)" in line
        elif inside and line.startswith("0x"):
            address, _, name = line.split()
            imports[int(address, 16)] = name
    by_address = {address: name for name, address in names.items()}
    resume = next((a for a, i in sorted(code.items())
                   if i == ("mov", "x16, x0") and code.get(a + 4, ("", ""))[0] == "add"), None)
    common.need(resume, f"{program.name}: no resume")
    faults = []
    for stub in stubs:
        for called in [0, *IDENTITY]:
            machine = Machine(code, by_address, start(), {})
            machine.stubs = imports
            faults += [f"after a call, {f}" for f in after_call(machine, stub, called)]
    faults += [f"in a new thread, {f}" for f in child(code, by_address, imports, resume, stubs[0])]
    return len(stubs), sorted(set(faults)), code, resume


def changed(program, output, address, word):
    """A copy of the program with one instruction replaced."""
    data, sections = common.sections(program)
    text = next(s for s in sections if s[2] <= address < s[2] + s[4] and s[3])
    data = bytearray(data)
    struct.pack_into("<I", data, text[3] + address - text[2], word)
    output.write_bytes(data)
    output.chmod(0o755)
    return output


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        source = common.ROOT / "macos/observe/threaded.rt"
        native = empty.program(prefix, empty.RUNTIME, folder / "native", source)
        hosted.build(prefix, source, folder / "threaded.s", "baseline", "macos")
        linked = hosted.link(folder / "threaded.s", folder / "linked")
        for program in (native, linked):
            count, faults, code, resume = examine(program)
            for fault in faults:
                print(f"  {fault}")
            common.need(not faults, f"{program.name}: {len(faults)} registers not kept")
            print(f"{program.name}: {count} stubs, each with the C call and six identity calls, "
                  "and a new thread: x0 to x15, x19 to x30, sp, the flags and all 128 bits of v0 "
                  "to v31 are as Linux leaves them")
        print(f"not kept: {', '.join(NOT_KEPT)}")

        # Controls: one restore of the gate made into `nop`, then one of a new thread.
        for what, wanted in (("x14, x15, [x16, #0x70]", {"x14", "x15"}),
                             ("q8, q9, [x17, #0x80]", {"v8", "v9"})):
            found = sorted(a for a, c in code.items() if c == ("ldp", what))
            common.need(found, f"no ldp {what}")
            for i, address in enumerate(found):
                altered = changed(linked, folder / f"altered-{min(wanted)}-{i}", address,
                                  0xD503201F)
                faults = examine(altered)[1]
                named = {re.search(r"(\w+) is ", f)[1] for f in faults}
                common.need(named == wanted, f"without ldp {what}: {faults}")
                print(f"control: without one `ldp {what}`, {faults[0]}")
