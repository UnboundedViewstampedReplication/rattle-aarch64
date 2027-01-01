# SPDX-License-Identifier: Apache-2.0
"""OW02. Small generator PT_LOAD geometry and page permissions for arbitrary sizes."""
from prove import MINI, anchor, prove, z

directory = MINI / "backend/src/Linker/Directory.antt"
header = directory.with_name("Header.antt")
anchor(directory,
       "in_pages size = (size / 4096 + 1) * 4096",
       "segment_start end = (end + 65535) / 65536 * 65536",
       "let rodata = 4096 + in_pages sizes.pointers in "
       "let text = segment_start (rodata + in_pages sizes.rodata) in "
       "let variables = segment_start (text + in_pages sizes.text) in "
       "let bss = variables + in_pages sizes.variables in "
       "let tables = bss + in_pages sizes.bss in",
       "ThreadLocals ↦ tables + in_pages 0",
       "end_of_image sizes = start_of sizes ThreadLocals + in_pages sizes.locals")
anchor(header, "flat_map (to_le_bytes w64) [ start, start, start ]",
       "segment 1 4 0 (text - 0) (text - 0) 65536, "
       "segment 1 5 text (variables - text) (variables - text) 65536, "
       "segment 1 6 variables (zeros - variables) (end - variables) 65536",
       "headers (start_of sizes Text) (start_of sizes Data) (start_of sizes Bss) "
       "(end_of_image sizes) entry")
anchor(directory.parent.with_suffix(".antt"), "ltb hints.sizes.text (2 ^ 26)",
       "+ in_pages hints.sizes.locals + 8 * 4096) (2 ^ 31)")


def pages(n):
    return (n / 4096 + 1) * 4096


def up(n, p):
    return (n + p - 1) / p * p


def layout(p):
    ptr, ro, code, var, bss, tls = sizes = z.Ints("ptr ro code var bss tls")
    base, entry, address = z.Ints("base entry address")
    rodata = 4096 + pages(ptr)
    text = up(rodata + pages(ro), 65536)
    data = up(text + pages(code), 65536)
    zeros = data + pages(var)
    tables = zeros + pages(bss)
    locals_at = tables + 4096
    end = locals_at + pages(tls)
    # ELF fields, in order: offset (= virtual address), filesz, memsz, flags.
    segments = [(0, text, text, 4), (text, data-text, data-text, 5),
                (data, zeros-data, end-data, 6)]
    pre = [*(n >= 0 for n in sizes), code < 2**26, end + 8*4096 < 2**31,
           base >= p, base % p == 0, base + up(end, p) <= 2**48]
    label = f"OW02 {p} "
    prove(label+"sections", pre, 4096+ptr <= rodata, rodata+ro <= text,
          text+code <= data, data+var <= zeros, zeros+bss <= tables,
          locals_at+tls <= end, end < 2**31, up(end, p) <= 2**31)
    rights = z.IntVal(0)
    for i, (off, filesz, memsz, flags) in enumerate(segments):
        lo, hi = base + off, base + off + up(memsz, p)
        # The next segment cannot alias the rounded mapping, even via padding.
        limit = base + segments[i+1][0] if i < 2 else base + up(end, p)
        prove(label+f"segment {i}", pre, off >= 0, off % 65536 == 0, lo % p == 0,
              filesz > 0, filesz <= memsz, off + filesz <= zeros,
              base <= lo, lo + memsz <= hi, hi <= limit, hi <= 2**48)
        mapped = z.And(lo <= address, address < hi)
        rights = z.If(mapped, flags, rights)
        # Every mapped file byte uses the same offset before and after rounding.
        ofs = (off / p)*p + address - (lo / p)*p
        prove(label+f"segment {i} file bytes", pre+[lo <= address, address < lo+filesz],
              ofs == address-base, ofs >= off, ofs < zeros)
    expected = z.If(z.Or(address < base, address >= base+up(end, p)), 0,
                    z.If(address < base+text, 4, z.If(address < base+data, 5, 6)))
    prove(label+"effective rights and W xor X", pre, rights == expected,
          z.Or(rights == 0, rights == 4, rights == 5, rights == 6))
    prove(label+"entry fetch", pre+[text <= entry, entry % 4 == 0,
          entry+4 <= text+code, address >= base+entry, address < base+entry+4],
          rights == 5, address < base+zeros)
    prove(label+"BSS and TLS zero-fill range", pre+[base+zeros <= address, address < base+end],
          rights == 6, address-base >= zeros, address < base+up(end, p))


if __name__ == "__main__":
    for granule in (4096, 65536):
        layout(granule)
