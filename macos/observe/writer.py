# SPDX-License-Identifier: Apache-2.0
"""One build at a time: a linked Mac program together with what the Mac writer read for it, the
assembly or the ELF image. The image segment has to be that file's code, no call leaves it, the assembly
names none of `mmap`, `munmap` and `pthread_create`, and `image`'s rule holds for the whole program.
A check of each build, not a theorem about all builds."""

from pathlib import Path
import re
import shutil
import struct
import sys

import barriers
import common
import image
import paths

RUNTIME = common.ROOT / "rattle/compiler/backend/aarch64/macos"
SEGMENT = ("__RTEXT", "__text")
# The bits of a relocated word that the link leaves as they are, by the kind of ARM64 relocation.
KEPT = {2: 0xFC000000, 3: 0x9F00001F, 4: 0xFFC003FF, 5: 0x9F00001F, 6: 0x000003FF}


def section(path, name):
    data, found = common.sections(path)
    for entry in found:
        if entry[:2] == name:
            return data, entry
    raise common.Failed(f"{path}: no section {','.join(name)}")


def words(data, offset, length):
    return struct.unpack_from(f"<{length // 4}I", data, offset)


def relocated(data, name):
    """{offset in the section: relocation type} of an object file."""
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19:
            for i in range(struct.unpack_from("<I", data, at + 64)[0]):
                entry = at + 72 + 80 * i
                section_name, segment = struct.unpack_from("<16s16s", data, entry)
                if (segment.rstrip(b"\0").decode(), section_name.rstrip(b"\0").decode()) == name:
                    first, count = struct.unpack_from("<II", data, entry + 56)
                    pairs = (struct.unpack_from("<iI", data, first + 8 * k) for k in range(count))
                    return {address: info >> 28 for address, info in pairs}
        at += size
    return {}


def from_assembly(linked, source, folder):
    """The image segment's words are those that the assembly assembles to, relocations aside."""
    common.run("xcrun", "clang", "-arch", "arm64", "-Wa,-L", "-c", "-x", "assembler", source, "-o", folder / "image.o")
    data, entry = section(folder / "image.o", SEGMENT)
    made, kinds = words(data, entry[3], entry[4]), relocated(data, SEGMENT)
    common.need(len(made) == len(linked), f"not from this assembly: {len(made)} words of code, the file has {len(linked)}")
    for i, (word, other) in enumerate(zip(made, linked)):
        kept = KEPT.get(kinds.get(4 * i), 0xFFFFFFFF)
        common.need(word & kept == other & kept,
                    f"not from this assembly: word {i} is {other:#010x}, and it assembles to {word:#010x}")


def from_elf(linked, data):
    """The image segment's words are the ELF's code, except that each `svc` is a branch to one of the
    writer's own stubs, which follow the code. Returns how many words those are."""
    start, count = struct.unpack_from("<Q", data, 32)[0], struct.unpack_from("<H", data, 56)[0]
    headers = [struct.unpack_from("<IIQQQQQQ", data, start + 56 * i) for i in range(count)]
    code = [h for h in headers if h[0] == 1 and h[1] & 1]
    common.need(len(code) == 1, "not from this image: it hasn't one segment of code")
    made = list(words(data, code[0][2], code[0][5]))
    while made and not made[-1]:
        made.pop()
    common.need(0 < len(made) <= len(linked), "not from this image: its code is longer than the file's")
    for i, (word, other) in enumerate(zip(made, linked)):
        stub = word & 0xFFE0001F == 0xD4000001 and other >> 26 == 5
        to = barriers.target(other, 4 * i) if stub else None
        common.need(word == other or stub and 4 * len(made) <= to < 4 * len(linked),
                    f"not from this image: word {i} is {other:#010x}, and the image has {word:#010x}")
    return len(linked) - len(made)


def checked(program, source):
    """What the file holds of the three calls, for this build."""
    data, entry = section(program, SEGMENT)
    start, linked = entry[2], words(data, entry[3], entry[4])
    read = source.read_bytes()
    with common.scratch() as folder:
        if read[:4] == b"\x7fELF":
            own = from_elf(linked, read)
            kind = f"the ELF image that the writer read ({own} words of stubs follow its code, the writer's own)"
        else:
            kind = "the assembly that the writer wrote"
            from_assembly(linked, source, folder)
    places = barriers.words(program)[0]
    three = {address for address, name in paths.stubs(program).items() if name in image.PROTECTED}
    for i, word in enumerate(linked):
        to = barriers.target(word, start + 4 * i)
        # A branch can reach a stub through a branch that the linker added.
        further = barriers.target(places.get(to, 0), to) if to and places.get(to, 0) >> 26 == 5 else None
        common.need(to not in three and further not in three,
                    f"a call from the image: {start + 4 * i:#x} reaches one of the three")
    calls = image.checked(program)
    if not read.startswith(b"\x7fELF"):
        named = re.search(rb"(?<![\w.$])_(mmap|munmap|pthread_create)(?![\w.$])", read)
        common.need(not named, f"the assembly names {named and named[0].decode()}")
    return kind, len(linked), calls


def report(program, source):
    kind, count, calls = checked(program, source)
    print(f"read {kind}: the {count} words of the image segment are that code, and none branches to the three")
    print(f"the {len(calls)} calls of mmap, munmap and pthread_create are the runtime's, each with its barriers")


def assembly(prefix, folder):
    """hello.rt as the kit's compiler writes it."""
    out = folder / "hello.s"
    common.run(sys.executable, "-B", common.ROOT / "macos/bootstrap/build.py", prefix,
               common.ROOT / "macos/hello.rt", "--emit-asm", "-o", out)
    return out


def link(runtime, source, program):
    common.run("/bin/sh", runtime / "link.sh", source, program)
    return program


def check(arguments):
    if arguments.program or arguments.source:
        common.need(arguments.program and arguments.source, "--program and --from go together")
        report(Path(arguments.program).resolve(), Path(arguments.source).resolve())
        return
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        source = assembly(prefix, folder)
        program = link(RUNTIME, source, folder / "hello")
        report(program, source)

        def refused(name, wanted, program, source):
            said = paths.refused(checked, program, source)
            common.need(wanted in said, f"{name} was refused for another reason: {said}")
            print(f"control {name}: {said}")

        runtime = folder / "runtime"
        shutil.copytree(RUNTIME, runtime)
        shim = runtime / "shim.c"
        text, count = re.subn(r"\n[ \t]*ORDER\(\);(?=\n[^\n]*= mmap\()", "", shim.read_text())
        common.need(count == 1, "the barrier before mmap is not where the control takes it out")
        shim.write_text(text)
        refused("a barrier left out of the runtime", "no barrier before",
                link(runtime, source, folder / "bare"), source)

        def edited(name, more):
            other = folder / f"{name}.s"
            other.write_text(source.read_text() + more)
            return other

        named = edited("named", "\n.weak_reference _mmap\n")
        refused("a name in the assembly", "the assembly names _mmap", program, named)
        called = edited("called", "\n.section __RTEXT,__text,regular,pure_instructions\n\tbl _mmap\n")
        refused("a call from the image", "a call from the image",
                link(RUNTIME, called, folder / "called"), called)
        pointed = edited("pointed", "\n.section __DATA,__data\n\t.p2align 3\n\t.quad _mmap\n")
        refused("a static pointer", "static pointer", link(RUNTIME, pointed, folder / "pointed"), pointed)
        longer = edited("longer", "\n.section __RTEXT,__text,regular,pure_instructions\n\tnop\n")
        refused("another assembly", "not from this assembly", program, longer)
