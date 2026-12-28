# SPDX-License-Identifier: Apache-2.0
"""Every way that a linked image can reach `mmap`, `munmap` and `pthread_create` is a direct call
with its barriers: the file's references, definitions, static pointers and branches."""

import re
import struct

import barriers
import common
import empty
import paths

PROTECTED = barriers.BOTH + barriers.BEFORE
# Names of libSystem that map or unmap memory or start a thread by another route, or find a function.
OTHER = ("___mmap", "___munmap", "_mach_vm_allocate", "_mach_vm_map", "_mach_vm_remap", "_mach_vm_deallocate",
         "_vm_allocate", "_vm_map", "_vm_remap", "_vm_deallocate", "_pthread_create_suspended_np",
         "_pthread_create_from_mach_thread", "_thread_create_running", "_dlopen", "_syscall", "___syscall")
# `dlsym` is allowed only with a constant name: clang's availability check, which `dup3` and `pipe2`
# bring in, asks for CoreFoundation's functions that way.
LOOKUP = "_dlsym"
# The fixtures: a macro of image.c, and what the check has to say of it.
FIXTURES = {
    "NO_BARRIER_BEFORE": "no barrier before", "NO_BARRIER_AFTER": "no barrier after", "TAIL_CALL": "by no call",
    "TAKEN_IN_CODE": "reference:", "STATIC_POINTER": "static pointer:", "DEFINED": "definition:",
    "BY_NAME": "by name:", "COMPUTED_NAME": "not a constant name", "OTHER_ROUTE": "another route:", "SYSTEM_CALL": "system call:",
}


def signed(value, bits):
    return value - (value >> bits - 1 << bits)


def addresses(data, found):
    """(at, address) for each instruction that leaves an address in a register or loads from one."""
    for segment, section, start, offset, length, flags, initial in found:
        if not initial & 4 or section in ("__stubs",) or not length:
            continue
        pages = {}
        for i, word in enumerate(struct.unpack_from(f"<{length // 4}I", data, offset)):
            at, rd, rn = start + 4 * i, word & 31, word >> 5 & 31
            immediate = signed((word >> 29 & 3) | (word >> 5 & 0x7FFFF) << 2, 21)
            if word & 0x9F000000 == 0x90000000:  # adrp
                pages[rd] = (at & ~0xFFF) + immediate * 0x1000
            elif word & 0x9F000000 == 0x10000000:  # adr
                pages[rd] = at + immediate
                yield at, pages[rd]
            elif word & 0xFF800000 == 0x91000000 and rn in pages:  # add, immediate
                pages[rd] = pages[rn] + ((word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0))
                yield at, pages[rd]
            elif word & 0xFFC00000 == 0xF9400000 and rn in pages:  # ldr, 64 bits
                yield at, pages[rn] + (word >> 10 & 0xFFF) * 8
            elif word & 0xFF000000 == 0x58000000:  # ldr, literal
                yield at, at + 4 * signed(word >> 5 & 0x7FFFF, 19)


def looked_up(data, found, stubs):
    """The names that the file asks `dlsym` for, each a constant at its one kind of call site."""
    lookup = next((a for a, name in stubs.items() if name == LOOKUP), None)
    if lookup is None:
        return []
    text = next(s for s in found if s[:2] == ("__TEXT", "__text"))
    words = struct.unpack_from(f"<{text[4] // 4}I", data, text[3])
    strings = next(s for s in found if s[:2] == ("__TEXT", "__cstring"))
    places = {text[2] + 4 * i: word for i, word in enumerate(words)}
    targets = {barriers.target(word, at) for at, word in places.items()}
    names = []
    for at, word in places.items():
        if barriers.target(word, at) != lookup:
            continue
        common.need(word >> 26 == 0x25, f"by name: {at:#x} reaches dlsym by no call")
        # adrp x1; add x1, x1; movn x0; bl
        page, add, handle = (places.get(at - back, 0) for back in (12, 8, 4))
        common.need(page & 0x9F00001F == 0x90000001 and add & 0xFFC003FF == 0x91000021
                    and handle & 0xFF80001F == 0x92800000 and not targets & {at - 8, at - 4, at},
                    f"by name: {at:#x} calls dlsym with not a constant name")
        pages = signed((page >> 29 & 3) | (page >> 5 & 0x7FFFF) << 2, 21)
        address = ((at - 12) & ~0xFFF) + pages * 0x1000 + (add >> 10 & 0xFFF)
        common.need(strings[2] <= address < strings[2] + strings[4], f"by name: not a constant name at {at:#x}")
        name = data[strings[3] + address - strings[2]:].split(b"\0", 1)[0].decode()
        common.need("_" + name not in PROTECTED + OTHER + (LOOKUP,), f"by name: the file asks dlsym for {name}")
        names.append(name)
    return names


def checked(program):
    """The calls of the protected functions, after every other way to them is refused."""
    imported = common.imports(program)
    routes = sorted(set(imported) & set(OTHER))
    common.need(not routes, f"another route: the program takes {', '.join(routes)}")
    for line in common.run("nm", "-m", program).splitlines():
        name = line.split()[-1]
        common.need(name not in PROTECTED or "(undefined)" in line, f"definition: the file defines {name}")
    data, found = common.sections(program)
    for segment, section, start, offset, length, flags, initial in found:
        if initial & 4:
            for i, word in enumerate(struct.unpack_from(f"<{length // 4}I", data, offset)):
                common.need(word & 0xFFE0001F != 0xD4000001, f"system call: an svc at {start + 4 * i:#x}")

    stubs = paths.stubs(program)
    looked_up(data, found, stubs)
    slots = {}
    for address in [a for a, name in stubs.items() if name in PROTECTED + (LOOKUP,)]:
        text = next(s for s in found if s[:2] == ("__TEXT", "__stubs"))
        page, load = struct.unpack_from("<II", data, text[3] + address - text[2])
        pages = signed((page >> 29 & 3) | (page >> 5 & 0x7FFFF) << 2, 21)
        slots[(address & ~0xFFF) + pages * 0x1000 + (load >> 10 & 0xFFF) * 8] = stubs[address]
    targets = {**{a: n for a, n in stubs.items() if n in PROTECTED + (LOOKUP,)}, **slots}

    for line in common.run("xcrun", "dyld_info", "-fixups", program).splitlines():
        hit = re.search(r"(0x[0-9A-Fa-f]+)\s+(?:(bind)|(rebase))\s+(\S+)", line)
        if not hit:
            continue
        at = int(hit[1], 16)
        if hit[2]:
            name = hit[4].rsplit("/", 1)[-1].split("+")[0].strip()
            common.need(name not in PROTECTED + (LOOKUP,) or slots.get(at) == name,
                        f"static pointer: {name} is bound at {at:#x}, outside its stub's slot")
        else:
            target = int(hit[4].split("+")[0], 16)
            common.need(target not in targets,
                        f"static pointer: {at:#x} holds the address of {targets.get(target)}")

    for at, address in addresses(data, found):
        common.need(address not in targets, f"reference: the code at {at:#x} takes {targets.get(address)}")

    if not slots:
        return {}
    return barriers.placed(program, None)


def fixture(folder, macro):
    program = folder / (macro or "whole")
    common.run("xcrun", "clang", "-arch", "arm64", "-O1", "-Wall", "-Werror", "-Wno-deprecated-declarations",
               *([] if macro == "TAIL_CALL" else ["-fno-optimize-sibling-calls"]),
               *([f"-D{macro}"] if macro else []), common.ROOT / "macos/observe/image.c", "-o", program)
    return program


def report(program):
    calls = checked(program)
    for name in PROTECTED:
        count = sum(call[0] == name for call in calls.values())
        print(f"{name}: {count} calls, each direct and with its barriers; no other way to it in the file")


def check(arguments):
    if arguments.program:
        report(arguments.program)
        return
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        report(empty.program(prefix, empty.RUNTIME, folder / "current", "paths.rt"))
        common.need(len(checked(fixture(folder, None))) == 3, "the whole fixture")
        for macro, wanted in FIXTURES.items():
            said = paths.refused(checked, fixture(folder, macro))
            common.need(wanted in said, f"{macro} was refused for another reason: {said}")
            print(f"control {macro}: {said}")
