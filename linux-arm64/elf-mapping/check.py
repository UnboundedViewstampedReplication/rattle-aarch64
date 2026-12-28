"""A static position-independent executable's memory, against what its file says it should be."""
import os
import struct
import subprocess
import sys
from bisect import bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common import CRATES, Kit, fail, must  # noqa: E402

PT_LOAD, PT_INTERP, PT_GNU_STACK = 1, 3, 0x6474E551
PF_X, PF_W, PF_R = 1, 2, 4
R_AARCH64_RELATIVE = 1027


class Elf:
    def __init__(self, data):
        self.data = data
        assert data[:6] == b"\x7fELF\x02\x01"
        kind, machine = struct.unpack_from("<HH", data, 16)
        assert (kind, machine) == (3, 183), "not a position-independent AArch64 executable"
        phoff, shoff = struct.unpack_from("<QQ", data, 32)
        phentsize, phnum, shentsize, shnum, shstrndx = struct.unpack_from("<HHHHH", data, 54)
        self.segments = []
        for i in range(phnum):
            type_, flags, offset, vaddr, _, filesz, memsz, align = struct.unpack_from(
                "<IIQQQQQQ", data, phoff + i * phentsize)
            self.segments.append((type_, flags, offset, vaddr, filesz, memsz, align))
        heads = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
        names = heads[shstrndx][4]
        text = lambda at: data[at:data.index(b"\0", at)].decode()
        self.sections = {text(names + h[0]): h for h in heads}
        self.relocations = {}
        rela = self.sections[".rela.dyn"]
        for at in range(rela[4], rela[4] + rela[5], 24):
            where, info, addend = struct.unpack_from("<QQq", data, at)
            assert info & 0xFFFFFFFF == R_AARCH64_RELATIVE, "a relocation of another kind"
            self.relocations[where] = addend
        table = self.sections[".symtab"]
        strings = heads[table[6]][4]
        found = []
        for at in range(table[4], table[4] + table[5], 24):
            name, info, _, index, value, size = struct.unpack_from("<IBBHQQ", data, at)
            if info & 15 == 1 and size:  # an object
                found.append((value, value + size, text(strings + name)))
        self.objects = sorted(found)

    def object_at(self, address):
        i = bisect_right(self.objects, (address, float("inf"))) - 1
        if i >= 0 and address < self.objects[i][1]:
            return self.objects[i][2]
        return None


def maps(text):
    """(start, end, rights, offset, path) of each line."""
    found = []
    for line in text.splitlines():
        parts = line.split(maxsplit=5)
        start, end = (int(x, 16) for x in parts[0].split("-"))
        found.append((start, end, parts[1], int(parts[2], 16), parts[5] if len(parts) > 5 else ""))
    return found


def rights(flags):
    return ("r" if flags & PF_R else "-") + ("w" if flags & PF_W else "-") + ("x" if flags & PF_X else "-") + "p"


def compare(elf, live, bias, read, page):
    """Refuse the first difference, and give the account of what was written since loading."""
    down, up = lambda n: n & -page, lambda n: (n + page - 1) & -page
    if any(s[0] == PT_INTERP for s in elf.segments):
        raise ValueError("the file asks for an interpreter")

    def at(address):
        for start, end, right, offset, path in live:
            if start <= address < end:
                return start, end, right, offset, path
        raise ValueError(f"address {address - bias:#x} of the file is not mapped")

    loads = [s for s in elf.segments if s[0] == PT_LOAD]
    relocated = set()
    written = {}
    for _, flags, offset, vaddr, filesz, memsz, _ in loads:
        first, file_end, end = down(vaddr), up(vaddr + filesz), up(vaddr + memsz)
        # Rights and backing, page by page.
        for p in range(first, end, page):
            start, _, right, where, path = at(bias + p)
            if right != rights(flags):
                raise ValueError(f"page {p:#x} has rights {right}, and its segment {rights(flags)}")
            if p < file_end:
                wanted = down(offset) + (p - first)
                if where + (bias + p - start) != wanted or not path.startswith("/"):
                    raise ValueError(f"page {p:#x} doesn't map the file at {wanted:#x}")
            elif path:
                raise ValueError(f"page {p:#x} should be anonymous, and maps {path}")
        # Bytes. A loader gives the file's bytes up to the segment's size in the file. Past it, a
        # writable segment is zero, and another one's last page still shows the file.
        if not flags & PF_W:
            if memsz != filesz:
                raise ValueError("a read-only segment with memory past its file")
            expected = elf.data[down(offset):offset + filesz]
            expected += elf.data[offset + filesz:down(offset) + (file_end - first)]
            expected += bytes(file_end - first - len(expected))
            found = read(bias + first, file_end - first)
            if found != expected:
                i = next(i for i in range(len(found)) if found[i] != expected[i])
                raise ValueError(f"byte {first + i:#x} of a segment with rights {rights(flags)} differs from the file")
            continue
        head = elf.data[down(offset):offset + filesz]
        step = 1 << 20
        for base in range(first, end, step):
            size = min(step, end - base)
            found = read(bias + base, size)
            expected = bytearray(size)
            part = head[base - first:base - first + size]
            expected[:len(part)] = part
            for where, addend in elf.relocations.items():
                if base <= where < base + size:
                    struct.pack_into("<Q", expected, where - base, (bias + addend) % 2**64)
                    value = struct.unpack_from("<Q", found, where - base)[0]
                    if value != (bias + addend) % 2**64:
                        raise ValueError(f"the word at {where:#x} isn't relocated: {value:#x}")
                    relocated.add(where)
            if found == expected:
                continue
            for word in range(0, size, 8):
                if found[word:word + 8] != expected[word:word + 8]:
                    name = elf.object_at(base + word)
                    if name is None:
                        raise ValueError(f"a write at {base + word:#x} is in no object of the file")
                    written[name] = written.get(name, 0) + 1
    if relocated != set(elf.relocations):
        raise ValueError("a relocation lies outside the writable segments")

    # Nothing both writable and executable, in the whole process.
    for start, end, right, _, path in live:
        if "w" in right and "x" in right:
            raise ValueError(f"writable and executable: {start:#x} {path}")
    stack = [s for s in elf.segments if s[0] == PT_GNU_STACK]
    if len(stack) != 1 or stack[0][1] & PF_X or [m[2] for m in live if m[4] == "[stack]"] != ["rw-p"]:
        raise ValueError("the stack's rights differ from the file's")
    return written


def check(kit, level, options):
    out = kit.work / f"waits-{level}"
    out.mkdir()
    program = out / "waits"
    crates = [f"{c}={kit.lib(c, 'rti')}" for c in CRATES]
    must([kit.rattle, "build", "--unproved", *options, "--crate-name", "waits", "--output", program,
          "--library-crates", ",".join(CRATES), *crates, f"waits={HERE / 'waits.rt'},core,std"], cwd=out)
    elf = Elf(program.read_bytes())
    process = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        own = ""
        for line in iter(process.stdout.readline, b""):
            if line == b"ready\n":
                break
            own += line.decode()
        live = maps(Path(f"/proc/{process.pid}/maps").read_text())
        image = lambda found: [m for m in found if m[4] == str(program)]
        if not image(live) or image(maps(own)) != image(live):
            fail("the program's own view of its image differs from the kernel's")
        bias = image(live)[0][0] - min(s[3] for s in elf.segments if s[0] == PT_LOAD)
        with open(f"/proc/{process.pid}/mem", "rb", buffering=0) as memory:
            def read(address, size):
                memory.seek(address)
                got = memory.read(size)
                if len(got) != size:
                    raise ValueError(f"only {len(got)} of {size} bytes could be read")
                return got

            page = os.sysconf("SC_PAGE_SIZE")
            written = compare(elf, live, bias, read, page)
            loads = [s for s in elf.segments if s[0] == PT_LOAD]
            print(f"{level}: {len(loads)} segments mapped as the file says, rights "
                  + " ".join(rights(s[1]) for s in loads)
                  + f"; {len(elf.relocations)} relocated words")
            print(f"{level}: startup also wrote, by object: "
                  + (", ".join(f"{n} ({c} words)" for n, c in sorted(written.items())) or "nothing"))
            if level == "dev":
                controls(elf, live, bias, read, page)
    finally:
        process.communicate(b"\n", timeout=30)
    if process.returncode:
        fail(f"{level}: the program ended with {process.returncode}")


def controls(elf, live, bias, read, page):
    """The same memory has to refuse a file that says something else."""
    loads = [s for s in elf.segments if s[0] == PT_LOAD]
    code = next(s for s in loads if s[1] & PF_X)

    def planted(change, reason):
        other = Elf(elf.data)
        change(other)
        try:
            compare(other, live, bias, read, page)
        except ValueError as refusal:
            if reason not in str(refusal):
                fail(f"a control was refused for another reason: {refusal}")
            print("control refused:", refusal)
            return
        fail(f"a control passed: {reason}")

    def flip(other):
        data = bytearray(other.data)
        data[code[2] + 64] ^= 1
        other.data = bytes(data)

    def writable_code(other):
        other.segments = [(s[0], s[1] | PF_W, *s[2:]) if s == code else s for s in other.segments]

    def addend(other):
        where = min(other.relocations)
        other.relocations[where] += 8

    def unnamed(other):
        other.objects = []

    planted(flip, "differs from the file")
    planted(writable_code, "has rights r-xp")
    planted(addend, "isn't relocated")
    planted(unnamed, "is in no object")


def main():
    kit = Kit(__doc__)
    for level, options in (("baseline", ["--baseline"]), ("dev", []), ("O3", ["-O3", "--no-fallback"])):
        try:
            check(kit, level, options)
        except ValueError as refusal:
            fail(f"{level}: {refusal}")
    print("PASS")


if __name__ == "__main__":
    main()
