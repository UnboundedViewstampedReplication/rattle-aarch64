# SPDX-License-Identifier: Apache-2.0
"""Static data and pointers of one linked program, against the image that the writer read.

statics.rt has initialised data, zeroed data and statics that point to other statics. The check
compiles it to an ELF image, links that with rattle-native of this checkout, and requires the image's
read-only and initialised bytes in the Mac file, its zeroed part as zero-fill, and each relocated
pointer to be the same object and offset: in the file, and in two running processes at different
slides. A changed byte and a redirected pointer in a copy are refused.
"""

import struct
import sys
from pathlib import Path

import common

sys.path.insert(0, str(common.ROOT / "macos/bootstrap"))
import build  # noqa: E402

SOURCE = Path(__file__).with_name("statics.rt")
RELATIVE = 0x403


class Image:
    """The loadable parts, names and relocations of a Rattle ARM64 executable."""

    def __init__(self, data):
        common.need(data[:4] == b"\x7fELF", "not an ELF image")
        phoff, shoff = struct.unpack_from("<QQ", data, 32)
        phnum, _, shnum, shstr = struct.unpack_from("<HHHH", data, 56)
        headers = [struct.unpack_from("<IIQQQQQQ", data, phoff + 56 * i) for i in range(phnum)]
        loads = [h for h in headers if h[0] == 1]
        common.need(len(loads) == 3, "the image hasn't three segments")
        # (address, file offset, bytes in the file, bytes in memory)
        self.ro, _, self.rw = [(h[3], h[2], h[5], h[6]) for h in loads]
        self.data = data
        sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + 64 * i) for i in range(shnum)]
        symtab = next(s for s in sections if s[1] == 2)
        strings = sections[symtab[6]][4]
        self.objects = {}
        for at in range(symtab[4], symtab[4] + symtab[5], 24):
            name, info, _, _, address, size = struct.unpack_from("<IBBHQQ", data, at)
            if size and info & 15 in (1, 2):
                text = data[strings + name:data.index(b"\0", strings + name)].decode()
                self.objects[text] = (address, size)

    def name(self, address):
        """`address` as object and offset, or as an offset into its segment."""
        for name, (start, size) in self.objects.items():
            if start <= address < start + size:
                return f"{name}+{address - start:#x}"
        for segment, (start, _, _, size) in (("read-only", self.ro), ("data", self.rw)):
            if start <= address < start + size:
                return f"{segment}+{address - start:#x}"
        return f"code or outside at {address:#x}"


def relocations(data):
    """{slot: (target, where the entry's target is in `data`)} of the guest that starts `data`."""
    phoff, = struct.unpack_from("<Q", data, 32)
    count, = struct.unpack_from("<H", data, 56)
    headers = [struct.unpack_from("<IIQQQQQQ", data, phoff + 56 * i) for i in range(count)]
    dynamic = next(h for h in headers if h[0] == 2)
    tags = {}
    for at in range(dynamic[3], dynamic[3] + dynamic[5], 16):
        tag, value = struct.unpack_from("<qQ", data, at)
        if not tag:
            break
        tags[tag] = value
    found = {}
    for at in range(tags[7], tags[7] + tags[8], 24):
        slot, kind, target = struct.unpack_from("<QQQ", data, at)
        common.need(kind == RELATIVE and slot not in found, f"a relocation of another kind at {slot:#x}")
        found[slot] = (target, at + 16)
    return found


def linked(program):
    """The Mac file, and where its read-only, data and zero-fill sections are."""
    data, found = common.sections(program)
    parts = {(s[0], s[1]): s for s in found}
    return data, parts[("__RRO", "__const")], parts[("__RDATA", "__data")], parts[("__RDATA", "__bss")]


def file_check(image, program):
    data, ro, rw, bss = linked(program)
    base = ro[2]
    guest = data[ro[3]:ro[3] + image.ro[2]]
    want, got = relocations(image.data), relocations(guest)
    common.need(want.keys() == got.keys(), "the file relocates other slots than the image")
    for slot, (target, _) in want.items():
        common.need(got[slot][0] == target,
                    f"{image.name(slot)} points to {image.name(got[slot][0])}, not {image.name(target)}")
    for part, (address, offset, size, _), section in (("read-only", image.ro, ro), ("initialised", image.rw, rw)):
        common.need(section[2] == base + address, f"the {part} part is not at its place")
        made, read = image.data[offset:offset + size], data[section[3]:section[3] + size]
        if made != read:
            at = next(i for i, (a, b) in enumerate(zip(made, read)) if a != b) if len(made) == len(read) else len(read)
            raise common.Failed(f"other bytes at {image.name(address + at)}")
    address, _, in_file, in_memory = image.rw
    # What follows the initialised part is zero-fill, to the end of the image's memory.
    common.need(bss[2] == rw[2] + rw[4] and not bss[3] and bss[5] & 0xFF == 1,
                "the zeroed part is not zero-fill after the data")
    common.need(rw[4] >= in_file and bss[2] + bss[4] >= base + address + in_memory,
                "the zeroed part is smaller than the image's")
    padding = data[rw[3] + in_file:rw[3] + rw[4]]
    common.need(not any(padding), "bytes after the initialised part are not zero")
    return want


def run_once(program):
    lines = common.run(program).splitlines()
    address = {words[0]: int(words[1], 16) for words in map(str.split, lines[:3])}
    pointers = [int(line.split()[1], 16) for line in lines[3:8]]
    return address, pointers, [line.split()[2] for line in lines[3:8]] + [lines[8].split()[1]]


def process_check(image, program, want):
    """Each process has every static at the same slide, and its pointers are the file's."""
    static = {n: image.objects[f"app::{n}"][0] for n in ("DATA", "BYTES", "ZEROS", "POINTERS", "NAMES")}
    slots = [static["POINTERS"] + 8 * i for i in range(3)] + [static["NAMES"] + 16 * i for i in range(2)]
    expected = [image.name(want[slot][0]) for slot in slots]
    seen = {}
    for _ in range(40):
        address, pointers, values = run_once(program)
        slide = address["DATA"] - static["DATA"]
        for name in ("BYTES", "ZEROS"):
            common.need(address[name] - static[name] == slide, f"{name} has another slide than DATA")
        got = [image.name(p - slide) for p in pointers]
        for i, (a, b) in enumerate(zip(expected, got)):
            common.need(a == b, f"the running pointer {i} is {b}, not {a}")
        common.need(values == ["3", str(0x1122334455667788), "4", "6", "4", "0"], f"other values: {values}")
        seen[slide] = got
        if len(seen) == 2:
            return list(seen), expected
    raise common.Failed("forty runs had one slide")


def altered(program, copy, at, value):
    data = bytearray(program.read_bytes())
    data[at:at + len(value)] = value
    copy.write_bytes(data)
    copy.chmod(0o755)
    common.run("codesign", "--force", "--sign", "-", copy)
    return copy


def native(prefix, folder):
    """rattle-native of this checkout, which links an image; kit 0.3.2's takes only source."""
    for part in ("bin/rattle-bootstrap", "lib"):
        (folder / "writer" / part).parent.mkdir(parents=True, exist_ok=True)
        (folder / "writer" / part).symlink_to(prefix / part)
    common.run("/bin/sh", common.ROOT / "macos/native/build.sh", folder / "writer")
    return folder / "writer/bin/rattle-native"


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        linker = native(prefix, folder)
        elf, program = folder / "image.elf", folder / "statics"
        build.compile_project(prefix / "bin/rattle-bootstrap", prefix / "lib", SOURCE, folder, elf, linux=True)
        common.run(linker, "--image", elf, "-o", program)
        image = Image(elf.read_bytes())
        want = file_check(image, program)
        slides, expected = process_check(image, program, want)
        zeroed = image.rw[3] - image.rw[2]
        print(f"file: {image.ro[2]} read-only and {image.rw[2]} initialised bytes are the image's, "
              f"{zeroed} zeroed bytes are zero-fill, {len(want)} relocated pointers name the same objects")
        print(f"two processes, slides {slides[0]:#x} and {slides[1]:#x}: {', '.join(expected)}")

        data, ro, rw, _ = linked(program)
        slot = image.objects["app::POINTERS"][0]
        entry = relocations(data[ro[3]:ro[3] + image.ro[2]])[slot][1]
        other = image.objects["app::DATA"][0] + 8
        moved = altered(program, folder / "redirected", ro[3] + entry, struct.pack("<Q", other))
        byte = rw[3] + image.objects["app::NAMES"][0] + 8 - image.rw[0]
        changed = altered(program, folder / "changed", byte, b"\x05")
        for what, wanted, copy in (("a redirected pointer", "points to app::DATA+0x8", moved),
                                   ("a changed byte", "other bytes at app::NAMES+0x8", changed)):
            try:
                file_check(image, copy)
            except common.Failed as failure:
                common.need(wanted in str(failure), f"{what} was refused for another reason: {failure}")
                print(f"control {what}: {failure}")
            else:
                raise common.Failed(f"{what} was accepted")
        try:
            process_check(image, moved, want)
        except common.Failed as failure:
            print(f"control the redirected copy, running: {failure}")
        else:
            raise common.Failed("the redirected copy ran with the expected pointers")
