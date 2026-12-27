# SPDX-License-Identifier: Apache-2.0
"""Keep hosted ARM64 syscall stubs executable when the guest code fills its page."""
from pathlib import Path
import subprocess

# The regular writer reserves the tail of __RTEXT. The hosted link also
# has an executable host segment, so only overflow needs a separate section.
ORIGINAL = '''    if execute.address.wrapping_add(code_bytes).wrapping_add(stubs) > write.address {
        return Err(String::from("error: no room for the stubs after the code"));
    }
    put_stubs(&mut out, sites);'''
HOSTED = r'''    let available = write.address.checked_sub(execute.address)
        .and_then(|span| span.checked_sub(code_bytes))
        .ok_or("error: overlapping code and write segments")?;
    if stubs > available {
        out.push_str(".section __TEXT,__rat_stubs,regular,pure_instructions\n.p2align 2\n");
    }
    put_stubs(&mut out, sites);'''


def translator(mir_replay):
    """Build the same checked writer with a hosted-only overflow section."""
    module = mir_replay.translator(Path("."))
    source = Path("macos.rs")
    text = source.read_text()
    if text.count(ORIGINAL) != 1:
        raise ValueError("unrecognized macOS stub placement code")
    source.write_text(text.replace(ORIGINAL, HOSTED))
    subprocess.run(["rustc", "-O", source, "-o", "translator"], timeout=180, check=True)
    return module


def verify(archive, image, fixed, jumps, output):
    """Check all guest text bytes, including direct branches into both stub layouts."""
    import struct

    layout = archive.layout
    header = layout.header(image, 3)
    loads = archive.loads(image, header)
    text, = [s for s in archive.sections(image, header) if s[1:3] == (1, 6)]
    if text[3:5] != (loads[1][3], loads[1][2]) or text[5] > loads[1][5]:
        raise ValueError("unexpected executable text geometry")
    calls = archive.code_sites(image, text, header[4], jumps, layout.PROGRAM - layout.TABLE)
    files = {}
    segments, sections = archive.macho.layout(output, 2, file_ranges=files)
    base = segments["__RIMPORT"][0] + layout.PROGRAM
    pc = base + text[3]
    needed = len(calls) * 40
    gap = loads[2][3] - text[3] - text[5]
    section = sections.get(("__TEXT", "__rat_stubs"))
    if needed > gap:
        if not section or section[1] != needed or segments["__TEXT"][2] != 5:
            raise ValueError("missing executable host stubs")
        name, start = "__TEXT", section[0]
    else:
        if section:
            raise ValueError("unexpected host stub section")
        name, start = "__RTEXT", pc + text[5]
    with output.open("rb") as f:
        def read(seg, at, size):
            offset, length = files[seg]
            if at < 0 or at + size > length:
                raise ValueError("missing linked segment bytes")
            f.seek(offset + at)
            data = f.read(size)
            if len(data) != size:
                raise ValueError("truncated Mach-O")
            return data

        for seg, load, rights in zip(("__RRO", "__RTEXT", "__RDATA"), loads, (1, 5, 3)):
            address, capacity, prot = segments[seg]
            if (address != base + load[3] or capacity < load[6] or prot != rights):
                raise ValueError(f"{seg} placement or permissions changed")
            if seg != "__RTEXT" and read(seg, 0, load[5]) != image[load[2]:load[2] + load[5]]:
                raise ValueError(f"{seg} differs from original guest")
        if read("__RIMPORT", layout.TABLE, 32) != fixed[:32]:
            raise ValueError("hosted entry changed")
        for slot in jumps.values():
            archive.jump(read("__RIMPORT", layout.TABLE + slot, 12))

        expected = bytearray(image[text[4]:text[4] + text[5]])
        stubs = read(name, start - segments[name][0], needed)
        for index, offset in enumerate(calls):
            target = start + index * 40
            delta = target - (pc + offset)
            if delta % 4 or not -(1 << 27) <= delta < 1 << 27:
                raise ValueError("out-of-range system call branch")
            struct.pack_into("<I", expected, offset, 0x14000000 | ((delta >> 2) & 0x3ffffff))
            # The address saved by ADRP/ADD in each stub must point at the
            # instruction following this syscall, including across page boundaries.
            page, add = struct.unpack_from("<II", stubs, index * 40 + 24)
            pages = (((page >> 5) & 0x7ffff) << 2) | ((page >> 29) & 3)
            pages = (pages ^ (1 << 20)) - (1 << 20)
            back = ((target + 24) & -4096) + pages * 4096 + ((add >> 10) & 4095)
            if (page & 0x9f00001f != 0x90000011 or add & 0xffc003ff != 0x91000231
                    or back != pc + offset + 4):
                raise ValueError("incorrect syscall return address")
        if read("__RTEXT", 0, len(expected)) != expected:
            raise ValueError("linked guest code or syscall branch differs")
    return {"syscalls": len(calls), "stub_segment": name, "text_size": text[5], "gap": gap}
