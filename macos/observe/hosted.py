# SPDX-License-Identifier: Apache-2.0
"""Builds with the kit's hosted compiler, which has all three generators."""

import argparse
import struct
import subprocess
import sys

import common

sys.path.insert(0, str(common.ROOT / "macos"))
import cross  # noqa: E402

GENERATORS = {"baseline": "--baseline", "quick": None, "O3": "-O3"}


def build(prefix, source, output, generator, target, notes=False, extra=(), inside=False):
    """Build `source` for `target`, linux (an ELF file with symbols) or macos (assembly).

    A program keeps the path of its source for its panics. With `inside` the compiler runs in
    the source's folder and gets the bare name, so the program has no path of this machine.
    Returns what the compiler said on standard error."""
    arguments = argparse.Namespace(
        compiler=str(prefix / "bin/rattle-host"), library=prefix / "share/rattle/library",
        image=None, mode=GENERATORS[generator])
    command = [str(word) for word in cross.command(arguments, source, output.parent)]
    command[command.index("--output") + 1] = str(output)
    command[command.index("--target") + 1] = f"aarch64-{target}"
    if notes:
        command.insert(command.index("--unproved"), "--notes")
    for flag in extra:
        command.insert(command.index("--unproved"), flag)
    if inside:
        command = [word.replace(f"={source.parent}/", "=") for word in command]
    done = subprocess.run(command, capture_output=True, text=True, timeout=3600,
                          stdin=subprocess.DEVNULL, cwd=source.parent if inside else None)
    common.need(done.returncode == 0, f"{generator} build failed: {done.stderr[-2000:]}")
    return done.stderr


def link(assembly, output):
    common.run("/bin/sh", cross.LINK, assembly, output)
    return output


def functions(elf):
    """(name, offset in the executable segment, words) of each function of a linked ELF file."""
    data = elf.read_bytes()
    table, headers = struct.unpack_from("<QQ", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    loads = [struct.unpack_from("<IIQQQQ", data, table + size * i) for i in range(count)]
    start, file = next((load[3], load[2]) for load in loads if load[0] == 1 and load[1] & 1)
    size, count = struct.unpack_from("<HH", data, 58)
    sections = [struct.unpack_from("<IIQQQQII", data, headers + size * i) for i in range(count)]
    found = []
    for _, kind, _, _, offset, length, strings, _ in sections:
        if kind != 2:
            continue
        names = sections[strings][4]
        for at in range(offset, offset + length, 24):
            name, info, _, _, value, bytes_ = struct.unpack_from("<IBBHQQ", data, at)
            if info & 15 != 2:
                continue
            text = data[names + name:data.index(b"\0", names + name)].decode()
            words = struct.unpack_from(f"<{bytes_ // 4}I", data, file + value - start)
            found.append((text, value - start, words))
    common.need(found, f"{elf.name} has no functions")
    return found


def mac_code(program):
    data, sections = common.sections(program)
    offset, length = next((o, n) for segment, name, _, o, n, *_ in sections
                          if (segment, name) == ("__RTEXT", "__text"))
    return struct.unpack_from(f"<{length // 4}I", data, offset)


def same_code(elf, program):
    """The Mac file's code is the ELF file's but for its system calls, so its symbols are too."""
    mac = mac_code(program)
    for name, offset, words in functions(elf):
        there = mac[offset // 4:offset // 4 + len(words)]
        differ = [i for i, (a, b) in enumerate(zip(words, there))
                  if a != b and a & 0xFFE0001F != 0xD4000001]
        common.need(len(there) == len(words) and not differ,
                    f"{program.name}: the code of {name} isn't that of {elf.name}")
