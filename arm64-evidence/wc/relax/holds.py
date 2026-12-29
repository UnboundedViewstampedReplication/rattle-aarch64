#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Checks that a signed Mac executable holds the linked AArch64 image that it was made of.

  holds.py PREFIX SOURCE              build both with the compiler under PREFIX, then check
  holds.py PREFIX SOURCE --controls   then check that four patched copies are refused
  holds.py PREFIX SOURCE --objects    then name the objects that were linked, and check that a changed
                                      one doesn't pass for them
  holds.py PREFIX SOURCE --native     build rattle-native from this checkout and check its files, with
                                      the stubs behind the code and before the image, and refusals
  holds.py FOLDER --built OTHER IMAGE
                                      FOLDER is kept/app that rattle/tests/kept_objects/built.py wrote,
                                      OTHER its kept/two. IMAGE is what `rattle-mac kept_objects/src/app.rt
                                      --prove --quick --keep-image IMAGE -o FILE` kept, with a kit of the
                                      same commit. The folder's image has to be that one, its objects the
                                      recorded ones, and the Mac file of the image has to hold it

SOURCE is a .rt file or a .crates list, PREFIX an installed bootstrap compiler. The comparison is the
one that Holds.antt states (`words_hold`, `stub_holds`, the bytes of the data); this script is a second
writing of it, not a proof of it."""
import hashlib
import os
import platform
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

BASE = 0x1_0100_0000
ROOT = Path(__file__).resolve().parents[3]


def number(data, at, width):
    if at < 0 or at + width > len(data):
        raise ValueError("a file is cut short")
    return int.from_bytes(data[at:at + width], "little")


def image_of(elf):
    """The linked image: its three segments, its code, its functions and its entry."""
    table, size, count = number(elf, 32, 8), number(elf, 54, 2), number(elf, 56, 2)
    loads = []
    for index in range(count):
        at = table + index * size
        if number(elf, at, 4) == 1:
            loads.append(dict(offset=number(elf, at + 8, 8), address=number(elf, at + 16, 8),
                              file=number(elf, at + 32, 8), memory=number(elf, at + 40, 8)))
    if len(loads) != 3:
        raise ValueError("the image has no three segments")
    table, count = number(elf, 40, 8), number(elf, 60, 2)
    code, functions = None, []
    for index in range(1, count):
        at = table + index * 64
        kind = number(elf, at + 4, 4)
        if kind == 1 and number(elf, at + 8, 8) & 4:
            code = number(elf, at + 32, 8)
        if kind == 2:
            start, length = number(elf, at + 24, 8), number(elf, at + 32, 8)
            for symbol in range(start, start + length, 24):
                if number(elf, symbol + 4, 1) & 15 == 2:
                    first = number(elf, symbol + 8, 8) - loads[1]["address"]
                    functions.append((first, first + number(elf, symbol + 16, 8)))
    if code is None or not functions:
        raise ValueError("the image has no code section or no functions")
    return loads, code, functions, number(elf, 24, 8)


def mach(data):
    """The segments of a Mach-O file, and where `_rat_entry` is."""
    if number(data, 0, 4) != 0xFEEDFACF:
        raise ValueError("not a 64-bit Mach-O file")
    at, segments, symbols = 32, {}, None
    for _ in range(number(data, 16, 4)):
        command, size = number(data, at, 4), number(data, at + 4, 4)
        if command == 0x19:
            name = data[at + 8:at + 24].rstrip(b"\0").decode()
            segments[name] = dict(address=number(data, at + 24, 8), size=number(data, at + 32, 8),
                                  offset=number(data, at + 40, 8), file=number(data, at + 48, 8),
                                  rights=number(data, at + 60, 4))
        if command == 2:
            symbols = [number(data, at + 8 + 4 * i, 4) for i in range(4)]
        at += size
    entry = None
    if symbols:
        table, count, strings, _ = symbols
        for index in range(count):
            here = table + 16 * index
            name = strings + number(data, here, 4)
            if data[name:data.index(b"\0", name)] == b"_rat_entry":
                entry = number(data, here + 8, 8)
    if entry is None:
        raise ValueError("no _rat_entry")
    return segments, entry


def offset_of(segments, address, length):
    for segment in segments.values():
        k = address - segment["address"]
        if 0 <= k and k + length <= segment["file"]:
            return segment["offset"] + k
    raise ValueError(f"{address:#x} is in no segment of the file")


def field_page(place, target):
    pages = ((target >> 12) - (place >> 12)) % 2 ** 64
    if not (pages < 2 ** 20 or pages >= 2 ** 64 - 2 ** 20):
        raise ValueError("a stub is beyond the reach of adrp")
    pages %= 2 ** 32
    return (pages % 4) * 2 ** 29 + (pages // 4 % 2 ** 19) * 2 ** 5


def stub_holds(data, segments, target, back):
    at = offset_of(segments, target, 40)
    w = [number(data, at + 4 * i, 4) for i in range(10)]
    return (w[0] == 0xD53BD070 and w[1] == 0x927DF210
            and w[2] >> 31 == 1 and (w[2] >> 24) % 32 == 16 and w[2] % 32 == 17
            and w[3] >> 22 == 0x3E5 and w[3] % 32 == 17
            and w[4] == 0xF8716A10 and w[5] == 0xF9000200
            and w[6] == 0x90000011 + field_page(target + 24, back)
            and w[7] == 0x91000231 + (back % 4096) * 1024
            and w[8] == 0xF9004E11 and w[9] >> 26 == 5)


def adrp_page(word, place):
    pages = (word >> 5 & 0x7FFFF) * 4 + (word >> 29 & 3)
    return (place & ~0xFFF) + (pages - (pages >> 20 << 21)) * 0x1000


def launch_target(data, segments, at):
    """Where rattle-native's launcher at `at` jumps: the image's address and the quad in the file."""
    w = [number(data, offset_of(segments, at, 24) + 4 * i, 4) for i in range(6)]
    if not (w[0] & 0x9F00001F == 0x90000010 and w[1] & 0xFFC003FF == 0x91000210
            and w[2] & 0x9F00001F == 0x90000011 and w[3] & 0xFFC003FF == 0xF9400231
            and w[4] == 0x8B110201 and w[5] == 0xD61F0020):
        raise ValueError("_rat_entry is not the image's entry or the launcher's")
    image = adrp_page(w[0], at) + (w[1] >> 10 & 0xFFF)
    quad = adrp_page(w[2], at + 8) + (w[3] >> 10 & 0xFFF) * 8
    return image, number(data, offset_of(segments, quad, 8), 8)


def check(elf, data, native=False):
    loads, code, functions, entry = image_of(elf)
    segments, entry_at = mach(data)
    read, execute, write = loads
    # rattle-native puts the image where its runtime's segments begin, and may put all stubs there
    # first, which moves the image by whole pages.
    before, region, base = segments.get("__RSTUBS"), BASE, BASE
    if native:
        first = before or segments.get("__RRO")
        if first is None or first["address"] % 16384:
            raise ValueError("the image is not on a 16 KiB boundary")
        region = base = first["address"]
    if before is not None:
        if not native or before["size"] % 16384 or before["rights"] != 5:
            raise ValueError("__RSTUBS is not at its place")
        base += before["size"]
    for name, load, rights in (("__RRO", read, 1), ("__RTEXT", execute, 5), ("__RDATA", write, 3)):
        segment = segments.get(name)
        if segment is None or segment["address"] != base + load["address"]:
            raise ValueError(f"{name} is not at its place")
        if segment["address"] % 16384 or segment["offset"] % 16384:
            raise ValueError(f"{name} is not on a 16 KiB boundary")
        # Behind the code, the image's second segment is padding, which the file needn't have.
        if segment["rights"] != rights or (name != "__RTEXT" and segment["size"] < load["memory"]):
            raise ValueError(f"{name} has wrong rights or too little room")
    for name, load in (("__RRO", read), ("__RDATA", write)):
        segment, length = segments[name], load["file"]
        if segment["file"] < length or data[segment["offset"]:segment["offset"] + length] \
                != elf[load["offset"]:load["offset"] + length]:
            raise ValueError(f"the bytes of {name} are not the image's")
        # Behind the image's bytes there are only zeros.
        if any(data[segment["offset"] + length:segment["offset"] + segment["file"]]):
            raise ValueError(f"{name} has more than zeros behind the image's bytes")

    inside = bytearray(code // 4)
    for first, last in functions:
        inside[first // 4:last // 4] = b"\x01" * ((last - first) // 4)
    made = segments["__RTEXT"]
    if made["file"] < code:
        raise ValueError("__RTEXT is shorter than the code")
    calls = 0
    for index in range(code // 4):
        e = number(elf, execute["offset"] + 4 * index, 4)
        m = number(data, made["offset"] + 4 * index, 4)
        svc = e % 32 == 1 and e >> 21 == 0x6A0
        if m == e and not (svc and inside[index]):
            continue
        place = made["address"] + 4 * index
        if not svc or m >> 26 != 5:
            raise ValueError(f"the word at {place:#x} is not the image's")
        offset = m % 2 ** 26
        target = place + 4 * offset - (2 ** 28 if offset >= 2 ** 25 else 0)
        if not stub_holds(data, segments, target, place + 4):
            raise ValueError(f"the branch at {place:#x} goes to no stub of its own")
        calls += 1
    # Plain, or a chained rebase: the low 36 bits are the address, from 0 or from the file's start.
    pointer = number(data, offset_of(segments, entry_at, 8), 8)
    target, start = pointer % 2 ** 36, segments["__TEXT"]["address"]
    values = (pointer, target, start + target)
    if pointer >> 63:
        raise ValueError("_rat_entry is not a plain or rebased pointer")
    if not native:
        if base + entry not in values:
            raise ValueError("_rat_entry is not the image's entry")
    else:
        at = next((v for v in values if start <= v < start + segments["__TEXT"]["size"]), None)
        if at is None:
            raise ValueError("_rat_entry is not in the host's code")
        image, distance = launch_target(data, segments, at)
        # The runtime's image is where the stubs or else the guest begin.
        if image != region or image + distance != base + entry:
            raise ValueError("the launcher does not go to the image's entry")
    return code // 4, calls, segments


def installed(prefix):
    sys.path.insert(0, str(prefix / "libexec/macos/bootstrap"))
    import build as bootstrap

    return bootstrap


def build(prefix, source, work):
    bootstrap = installed(prefix)
    out = []
    for linux, name in ((True, "image.elf"), (False, "image.s")):
        folder = work / ("linux" if linux else "mac")
        folder.mkdir()
        bootstrap.compile_project(prefix / "bin/rattle-bootstrap", prefix / "lib", source, folder,
                                  folder / name, linux=linux)
        out.append(folder / name)
    bootstrap.link(out[1], work / "program")
    return out[0].read_bytes(), (work / "program").read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def link(prefix, crate, objects, image):
    """The compiler's link step alone, as `compile_project` runs it."""
    libraries = installed(prefix).LIBS
    return subprocess.run([prefix / "bin/rattle-bootstrap", "link", "--library-crates", libraries,
                           "--crate-name", crate, "--output", image, "--unproved", *objects],
                          capture_output=True, text=True)


def objects_of(prefix, source, work):
    """The object files that the image is linked from: the library's and the project's."""
    bootstrap = installed(prefix)
    units = bootstrap.cross.project(source)
    libraries = [prefix / "lib" / f"{name}.object" for name in bootstrap.LIBS.split(",")]
    return units[-1][0], libraries + [work / "linux" / f"{unit[0]}.object" for unit in units]


def check_objects(prefix, source, work, elf, data):
    crate, objects = objects_of(prefix, source, work)
    for path in objects:
        print(f"object {digest(path.read_bytes())}  {path.name}")
    print(f"image  {digest(elf)}")
    print(f"file   {digest(data)}")
    again = work / "again.elf"
    result = link(prefix, crate, objects, again)
    if result.returncode or again.read_bytes() != elf:
        sys.exit("error: linking these objects again doesn't give the image")
    print("linking these objects again gave the image, byte for byte")

    literal = re.search(r'"([^"\\{}]{4,})"', source.read_text())
    own = objects[-1].read_bytes()
    at = own.find(literal.group(1).encode()) if literal else -1
    if at < 0:
        sys.exit("error: the control needs a string literal in the source")
    bad = work / "changed.object"
    bad.write_bytes(patched(own, at, own[at] ^ 1, 1))
    result = link(prefix, crate, objects[:-1] + [bad], work / "bad.elf")
    if result.returncode == 0 or "is damaged" not in result.stderr:
        sys.exit("error: the linker took an object with a changed byte")
    print("refused: an object with a changed byte (the linker: damaged object)")

    # A whole other object for the same crate, which the linker takes: one string begins otherwise.
    other = work / "other"
    (other / "linux").mkdir(parents=True)
    changed = other / source.name
    changed.write_text(source.read_text().replace(literal.group(0), '"-' + literal.group(0)[1:]))
    installed(prefix).compile_project(prefix / "bin/rattle-bootstrap", prefix / "lib", changed,
                                      other / "linux", other / "image.elf", linux=True)
    result = link(prefix, crate, objects[:-1] + [other / "linux" / objects[-1].name],
                  work / "swapped.elf")
    if result.returncode:
        sys.exit("error: the other object doesn't link: " + result.stderr)
    try:
        check((work / "swapped.elf").read_bytes(), data)
    except ValueError as error:
        print(f"refused: the file against the image linked with another object ({error})")
    else:
        sys.exit("error: accepted the image of another object")


def patched(data, at, value, width=4):
    out = bytearray(data)
    out[at:at + width] = value.to_bytes(width, "little")
    return bytes(out)


def launcher_control(data, segments, native):
    """For rattle-native's file: the launcher's distance to the entry, one word on."""
    if not native:
        return []
    start, size = segments["__TEXT"]["address"], segments["__TEXT"]["size"]
    pointer = number(data, offset_of(segments, mach(data)[1], 8), 8)
    target = pointer % 2 ** 36
    at = next(v for v in (pointer, target, start + target) if start <= v < start + size)
    w = [number(data, offset_of(segments, at, 24) + 4 * i, 4) for i in range(4)]
    quad = offset_of(segments, adrp_page(w[2], at + 8) + (w[3] >> 10 & 0xFFF) * 8, 8)
    return [("a launcher that enters one word on",
             patched(data, quad, number(data, quad, 8) + 4, 8), "does not go to the image's entry")]


def native_linker(prefix, work):
    """rattle-native from this checkout, beside links to the installed compiler and library."""
    made = work / "native-prefix"
    (made / "bin").mkdir(parents=True)
    (made / "bin/rattle-bootstrap").symlink_to(prefix / "bin/rattle-bootstrap")
    (made / "lib").symlink_to(prefix / "lib")
    subprocess.run(["/bin/sh", ROOT / "macos/native/build.sh", made], check=True)
    return made / "bin/rattle-native"


def check_native(prefix, source, work):
    """The files of `rattle-native --image`, with the stubs behind the code and before the image."""
    sys.path.insert(0, str(ROOT / "macos/native"))
    import boundary

    built, _ = build(prefix, source, work)
    linker = native_linker(prefix, work)
    for name, elf, apart in ((source.name, built, False), ("code up to the variables",
                                                            boundary.guest(0), True)):
        image, out = work / f"{int(apart)}.elf", work / f"{int(apart)}.native"
        image.write_bytes(elf)
        subprocess.run([linker, "--image", image, "-o", out], check=True, capture_output=True)
        data = out.read_bytes()
        words, calls, segments = check(elf, data, native=True)
        if ("__RSTUBS" in segments) != apart:
            sys.exit(f"error: {name}: the stubs are not in the expected placement")
        print(f"holds: {name}: {words} words of code, {calls} system calls through stubs "
              f"{'before the image' if apart else 'behind the code'}, the data and the entry")
        controls(elf, data, segments, native=True)


def controls(elf, data, segments, native=False):
    loads, code = image_of(elf)[:2]
    made, execute = segments["__RTEXT"], loads[1]
    words = [(number(elf, execute["offset"] + 4 * i, 4), number(data, made["offset"] + 4 * i, 4))
             for i in range(code // 4)]
    plain = next(i for i, (e, m) in enumerate(words) if e == m)
    call = next(i for i, (e, m) in enumerate(words) if e != m)
    m = words[call][1]
    place = made["address"] + 4 * call
    offset = m % 2 ** 26
    stub = offset_of(segments, place + 4 * offset - (2 ** 28 if offset >= 2 ** 25 else 0), 40)
    variable = segments["__RRO"]["offset"]
    for name, copy, expected in (
            ("a changed word of code", patched(data, made["offset"] + 4 * plain, words[plain][1] ^ 1),
             "is not the image's"),
            ("a changed byte of read-only data", patched(data, variable, data[variable] ^ 1, 1),
             "bytes of __RRO"),
            ("a call sent past its stub", patched(data, made["offset"] + 4 * call, m + 1),
             "goes to no stub of its own"),
            ("a stub that returns one word on",
             patched(data, stub + 28, number(data, stub + 28, 4) + (4 << 10)),
             "goes to no stub of its own"),
            *launcher_control(data, segments, native)):
        try:
            check(elf, copy, native)
        except ValueError as error:
            if expected not in str(error):
                sys.exit(f"error: {name} was refused for another reason: {error}")
            print(f"refused: {name} ({error})")
        else:
            sys.exit(f"error: accepted {name}")


def recorded(folder, objects, image):
    """These are the objects, and the image, that the verdict wrote."""
    record = dict(reversed(line.split()) for line in (folder / "record").read_text().splitlines())
    names = {path.name for path in objects}
    for name in sorted(set(record) - names - {"image.elf"}):
        raise ValueError(f"the object {name} is missing")
    for path in objects:
        if path.name not in record:
            raise ValueError(f"the object {path.name} is one too many")
        if digest(path.read_bytes()) != record[path.name]:
            raise ValueError(f"{path.name} is not the object that the verdict wrote")
    if digest(image) != record["image.elf"]:
        raise ValueError("the image is not the one that the verdict wrote")


def of_the_kit(image, kept):
    """The Mac kit's checked Quick build kept this image."""
    if image != kept:
        raise ValueError("the image is not the one of the Mac kit's build")


def check_built(folder, other, kept, work):
    """The objects in `folder` are the recorded ones, and the Mac file of their image holds it."""
    kit = Path(os.environ.get("RATTLE_KIT", Path.home() / ".local/share/rattle/current")).resolve()
    objects = sorted((folder / "objects").glob("*.object"))
    elf, made = (folder / "image.elf").read_bytes(), work / "program"
    try:
        of_the_kit(elf, kept.read_bytes())
    except ValueError as error:
        sys.exit(f"error: {error}")
    subprocess.run([kit / "bin/rattle-native", "--image", kept, "-o", made],
                   check=True, stdin=subprocess.DEVNULL, capture_output=True)
    data = made.read_bytes()
    try:
        recorded(folder, objects, elf)
    except ValueError as error:
        sys.exit(f"error: {error}")
    try:
        of_the_kit((other / "image.elf").read_bytes(), elf)
    except ValueError as error:
        print(f"refused: the other sample's image ({error})")
    else:
        sys.exit("error: the other sample's image passed for the kit's")
    for path in objects:
        print(f"object {digest(path.read_bytes())}  {path.name}")
    print(f"image  {digest(elf)}")
    print(f"file   {digest(data)}")
    words, calls, segments = check(elf, data, native=True)
    print(f"holds: {words} words of code, {calls} system calls through stubs, the data and the entry")
    controls(elf, data, segments, native=True)

    def altered(name, content):
        place = work / name.replace(" ", "-")
        place.mkdir()
        path = place / objects[0].name
        path.write_bytes(content)
        return path

    first = objects[0].read_bytes()
    theirs = (other / "objects" / objects[0].name).read_bytes()
    if theirs == first:
        sys.exit("error: the other folder has the same program object")
    changed = altered("a changed byte", patched(first, len(first) // 2, first[len(first) // 2] ^ 1, 1))
    table = altered("an altered table", theirs)
    extra = work / "9999.object"
    extra.write_bytes(objects[-1].read_bytes())
    for name, files, expected in (
            ("an object with a changed byte", [changed, *objects[1:]], "is not the object"),
            ("an object with an altered table", [table, *objects[1:]], "is not the object"),
            ("a missing object", objects[:-1], "is missing"),
            ("one object too many", [*objects, extra], "is one too many")):
        try:
            recorded(folder, files, elf)
        except ValueError as error:
            if expected not in str(error):
                sys.exit(f"error: {name} was refused for another reason: {error}")
            print(f"refused: {name} ({error})")
        else:
            sys.exit(f"error: accepted {name}")


def main():
    if sys.argv[2:3] == ["--built"] and len(sys.argv) == 5 and platform.system() == "Darwin":
        folder = Path(sys.argv[1]).resolve()
        other, kept = Path(sys.argv[3]).resolve(), Path(sys.argv[4]).resolve()
        with tempfile.TemporaryDirectory() as work:
            check_built(folder, other, kept, Path(work).resolve())
        return
    if len(sys.argv) < 3 or platform.system() != "Darwin":
        sys.exit(__doc__)
    prefix, source = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        if sys.argv[3:] == ["--native"]:
            check_native(prefix, source, work)
            print(f"(macOS {platform.mac_ver()[0]})")
            return
        elf, data = build(prefix, source, work)
        words, calls, segments = check(elf, data)
        print(f"holds: {words} words of code, {calls} system calls through their stubs, the data and "
              f"the entry, in {len(data)} bytes (macOS {platform.mac_ver()[0]})")
        if sys.argv[3:] == ["--controls"]:
            controls(elf, data, segments)
        if sys.argv[3:] == ["--objects"]:
            check_objects(prefix, source, work, elf, data)


if __name__ == "__main__":
    main()
