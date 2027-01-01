# SPDX-License-Identifier: Apache-2.0
"""One async program in two linked Mac files: where its code pointers go and what is trusted.

The program is rattle/tests/language/futures/sent: futures, closures and threads, in the crates
`app` and `jobs`. The check compiles it with the baseline generator and with -O3, links each image
with rattle-native of this checkout, and reads the Mac file. A test, not a proof.
"""

import struct
import sys
from collections import Counter

import common
import image as linked_image
import statics

SOURCE = common.ROOT / "rattle/tests/language/futures/sent"
APPLICATION = ("app::", "jobs::")
LIBRARY = ("core::", "std::", "alloc::", "os::", "heap::", "global::")
LEVELS = {"baseline": ["--baseline"], "O3": ["-O3", "--whole-program"]}
# The kit's own modules name the library crates and their order.
COMPILE = """
import subprocess, sys; from pathlib import Path
kit, source, image = map(Path, sys.argv[1:4])
sys.path[:0] = [str(kit / 'share/rattle/host'), str(kit / 'share/rattle/macos')]
import build, cross
crates = build.roots(source)
args = [build.COMPILER, 'build', '--unproved', '--threads', '4', '--target', 'aarch64-linux', *sys.argv[4:],
        '--library-crates', ','.join(n for n, _, _ in crates if n in cross.LIBRARY),
        '--crate-name', crates[-1][0], '--output', image]
args += [n + '=' + ','.join([str(p), *d]) for n, p, d in crates]
subprocess.run(args, check=True)
"""


def group(name):
    if name.startswith(APPLICATION):
        return "application"
    return "library" if name.startswith(LIBRARY) else "runtime"


class Code:
    """The functions of an image, and the words of the Mac file at their places."""

    def __init__(self, elf, program):
        data = self.image = statics.Image(elf.read_bytes())
        shoff, = struct.unpack_from("<Q", data.data, 40)
        count, = struct.unpack_from("<H", data.data, 60)
        headers = [struct.unpack_from("<IIQQQQIIQQ", data.data, shoff + 64 * i) for i in range(count)]
        text = next(s for s in headers if s[1] == 1 and s[2] & 4)
        self.low, self.high = text[3], text[3] + text[5]
        self.made = struct.unpack_from(f"<{text[5] // 4}I", data.data, text[4])
        self.functions = {n: (a, s) for n, (a, s) in data.objects.items() if self.low <= a < self.high}
        self.starts = {a: n for n, (a, s) in self.functions.items()}
        self.inside = {a: n for n, (start, size) in self.functions.items() for a in range(start, start + size, 4)}
        file, ro, _, _ = statics.linked(program)
        self.guest = file[ro[3]:ro[3] + data.ro[2]]
        section = next(s for s in common.sections(program)[1] if s[:2] == ("__RTEXT", "__text"))
        common.need(section[2] == ro[2] + self.low and section[4] >= text[5], "the code is not at its place")
        self.read = struct.unpack_from(f"<{text[5] // 4}I", file, section[3])

    def place(self, address):
        name = self.inside.get(address)
        return f"{name}+{address - self.functions[name][0]:#x}" if name else self.image.name(address)

    def pointers(self):
        """{data slot: function} of the code pointers that the Mac file relocates."""
        found = {}
        for slot, (target, _) in statics.relocations(self.guest).items():
            if not self.low <= target < self.high:
                continue
            common.need(target in self.starts,
                        f"the pointer at {self.image.name(slot)} goes to {self.place(target)}, not to a function's start")
            found[slot] = self.starts[target]
        return found

    def taken(self, name):
        """What one function reaches: its direct branches and the code addresses that it makes."""
        start, size = self.functions[name]
        for at in range(start, start + size, 4):
            i = (at - self.low) // 4
            word = self.read[i]
            target = None
            if word & 0x7C000000 == 0x14000000:  # b, bl
                target = at + 4 * linked_image.signed(word & 0x3FFFFFF, 26)
                if start <= target < start + size:
                    continue
                # An `svc` of the image is a branch to the writer's stub here.
                if self.made[i] & 0xFFE0001F == 0xD4000001:
                    continue
                common.need(target in self.starts, f"a branch at {self.place(at)} goes to {self.place(target)}")
            elif word & 0x9F000000 in (0x10000000, 0x90000000):  # adr, or adrp with the add after it
                far = linked_image.signed((word >> 29 & 3) | (word >> 5 & 0x7FFFF) << 2, 21)
                if word & 0x80000000:
                    after = self.read[i + 1]
                    if after & 0xFFC00000 != 0x91000000 or after >> 5 & 31 != word & 31:
                        continue
                    target = (at & ~0xFFF) + far * 0x1000 + (after >> 10 & 0xFFF)
                else:
                    target = at + far
                # An address between functions is a constant; one inside a function would be a continuation.
                common.need(target not in self.inside or target in self.starts,
                            f"{self.place(at)} makes the address {self.place(target)}")
            if target in self.starts:
                yield self.starts[target]

    def words(self):
        """Each application function has the image's words in the file."""
        names = [n for n in self.functions if group(n) == "application"]
        for name in names:
            start, size = self.functions[name]
            first, last = (start - self.low) // 4, (start - self.low + size) // 4
            common.need(self.made[first:last] == self.read[first:last], f"{name} has other words than in the image")
        return names

    def reachable(self, pointers):
        """From main and from every function that data points to, which is more than what runs."""
        seen, left = set(), ["app::main", *pointers.values()]
        while left:
            name = left.pop()
            if name not in seen:
                seen.add(name)
                if group(name) != "runtime":  # trusted, so not followed
                    left.extend(self.taken(name))
        return seen


def report(level, elf, program):
    code = Code(elf, program)
    pointers = code.pointers()
    statics.file_check(code.image, program)
    application = code.words()
    seen = code.reachable(pointers)
    sides = Counter(group(n) for n in code.functions)
    held = Counter(group(n) for n in pointers.values())
    reached = sum(n in seen for n in application)
    common.run(program)
    print(f"{level}: {len(pointers)} code pointers in data, all to a function's start "
          f"(application {held['application']}, library {held['library']}, runtime {held['runtime']})")
    print(f"{level}: {len(application)} application functions in the file with the image's words, "
          f"{reached} of them reachable")
    runtime = sorted(n for n in code.functions if group(n) == "runtime")
    calls = [n for n in runtime if not n.startswith("_table_")]
    print(f"{level}: functions of the image, application {sides['application']}, library {sides['library']}; "
          f"trusted runtime {sides['runtime']}: {', '.join(calls)} and {len(runtime) - len(calls)} table "
          f"entries, beside the Mac runtime that imports {len(common.imports(program))} names of libSystem")
    return code, pointers


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        linker = statics.native(prefix, folder)
        (folder / "jobs.rt").write_bytes((SOURCE / "jobs/src/lib.rt").read_bytes())
        (folder / "main.rt").write_bytes((SOURCE / "src/main.rt").read_bytes())
        (folder / "app.crates").write_text("jobs jobs.rt std\napp main.rt std jobs\n")
        for level, flags in LEVELS.items():
            elf, program = folder / f"{level}.elf", folder / level
            common.run(sys.executable, "-IB", "-c", COMPILE, prefix, (folder / "app.crates").resolve(), elf, *flags)
            common.run(linker, "--image", elf, "-o", program)
            code, pointers = report(level, elf, program)

            slot, name = next((s, n) for s, n in sorted(pointers.items())
                              if group(n) == "application" and n.endswith("Future::poll"))
            _, ro, _, _ = statics.linked(program)
            entry = statics.relocations(code.guest)[slot][1]
            moved = statics.altered(program, folder / f"{level}-moved", ro[3] + entry,
                                    struct.pack("<Q", code.functions[name][0] + 4))
            try:
                Code(elf, moved).pointers()
            except common.Failed as failure:
                common.need(f"{name}+0x4" in str(failure), f"refused for another reason: {failure}")
                print(f"{level} control: {failure}")
            else:
                raise common.Failed(f"{level}: a pointer 4 bytes into {name} was accepted")
    print("a test of one program, not a proof: no theorem covers these files")
