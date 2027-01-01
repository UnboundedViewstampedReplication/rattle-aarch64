// SPDX-License-Identifier: Apache-2.0
// The specific AArch64 ET_DYN format written by Rattle link --unproved.
// Implements the symbol-range and gate conventions of compiler/cli/src/macos.rt.
// The bootstrap creates the input in a private directory. There is no ELF CLI.
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <err.h>

typedef uint8_t byte;
enum { PAGE_BYTES = 16384, MAX_FILE = 64 << 20, MAX_IMAGE = 1 << 30 };

typedef struct {
    byte ident[16];
    uint16_t type, machine;
    uint32_t version;
    uint64_t entry, programs, sections;
    uint32_t flags;
    uint16_t size, psize, pcount, ssize, scount, names;
} Elf;
typedef struct { uint32_t type, flags; uint64_t off, addr, physical, file, mem, align; } Load;
typedef struct {
    uint32_t name, type;
    uint64_t flags, addr, off, size;
    uint32_t link, info;
    uint64_t align, stride;
} Section;
typedef struct {
    uint32_t name;
    byte info, other;
    uint16_t section;
    uint64_t addr, size;
} Symbol;
_Static_assert(sizeof(Elf)==64 && sizeof(Load)==56 &&
               sizeof(Section)==64 && sizeof(Symbol)==24, "ELF64 sizes");
typedef struct {
    const byte *bytes;
    Load ro, rx, rw;
    uint64_t entry, code_size, text;
    const Symbol *symbols;
    size_t count;
} Guest;

// A hosted compiler is larger than any program that a user builds.
static size_t max_file = MAX_FILE;

static uint64_t up(uint64_t n, uint64_t alignment) {
    return (n + alignment - 1) & ~(alignment - 1);
}

static const void *range(const byte *image, size_t size, uint64_t offset, uint64_t n) {
    if (offset > size || n > size - offset || offset % 8)
        errx(1, "invalid Rattle image range");
    return image + offset;
}

static Guest parse(const byte *image, size_t size) {
    const Elf *e = range(image, size, 0, sizeof(Elf));
    if (memcmp(e->ident, "\177ELF\2\1\1", 7) || e->type != 3 || e->machine != 183 ||
        e->size != sizeof(Elf) || e->psize != sizeof(Load) || e->ssize != sizeof(Section))
        errx(1, "expected a Rattle ARM64 executable");
    const Load *ph = range(image, size, e->programs, e->pcount * sizeof(Load));
    Guest g = {.bytes=image, .entry=e->entry};
    Load *parts[] = {&g.ro, &g.rx, &g.rw};
    size_t n = 0;
    for (size_t i = 0; i < e->pcount; i++) {
        if (ph[i].type != 1) continue;
        if (n == 3 || ph[i].mem < ph[i].file) errx(1, "invalid guest segments");
        range(image, size, ph[i].off, ph[i].file);
        *parts[n++] = ph[i];
    }
    Load ro = g.ro, rx = g.rx, rw = g.rw;
    if (n != 3 || ro.flags != 4 || rx.flags != 5 || rw.flags != 6 ||
        ro.addr || !ro.file || rx.addr % PAGE_BYTES || rw.addr % PAGE_BYTES ||
        ro.mem > rx.addr || rx.addr >= rw.addr || rx.mem > rw.addr - rx.addr ||
        rw.addr > max_file || rw.file > max_file - rw.addr || rw.file % 4096 ||
        rw.mem > MAX_IMAGE - rw.addr || rw.addr + up(rw.mem, PAGE_BYTES) >= MAX_IMAGE)
        errx(1, "unsupported guest layout (64 MiB disk, under 1 GiB virtual)");
    const Section *sh = range(image, size, e->sections, e->scount * sizeof(Section));
    for (size_t i = 1; i < e->scount; i++) {
        const Section *s = &sh[i];
        if (s->type == 1 && (s->flags & 4)) {
            if (g.text || s->addr != rx.addr || s->off != rx.off ||
                !s->size || s->size % 4 || s->size > rx.file)
                errx(1, "invalid guest code section");
            g.text = i;
            g.code_size = s->size;
        }
        if (s->type == 2) {
            if (g.symbols || s->stride != sizeof(Symbol) || s->size % sizeof(Symbol))
                errx(1, "invalid guest symbol table");
            g.symbols = range(image, size, s->off, s->size);
            g.count = s->size / sizeof(Symbol);
        }
    }
    if (!g.count || !g.text) errx(1, "missing guest symbols or code");
    return g;
}

static uint32_t branch(int64_t pc, int64_t dest) {
    int64_t diff = dest - pc;
    if (diff % 4 || diff < -(1 << 27) || diff >= (1 << 27))
        errx(1, "ARM64 branch out of range");
    return 0x14000000u | ((uint32_t)(diff / 4) & 0x03ffffffu);
}

static uint32_t adrp(uint64_t pc, uint64_t target) {
    // All targets are in the runtime and contiguous guest, less than 1 GiB apart.
    uint32_t pages = (uint32_t)((target >> 12) - (pc >> 12));
    return 0x90000011u | ((pages & 3) << 29) | (((pages >> 2) & 0x7ffff) << 5);
}

static bool is_call(const Guest *g, uint64_t at) {
    uint32_t word;
    memcpy(&word, g->bytes + g->rx.off + (at - g->rx.addr), 4);
    return (word & 0xffe0001fu) == 0xd4000001u;
}

enum { STUB_BYTES = 40 };

// Check the function symbols and count the bytes of stubs that their calls need.
static size_t stub_bytes(Guest g) {
    uint64_t cursor = g.rx.addr, end = cursor + g.code_size;
    size_t need = 0;
    bool entry = false;
    for (size_t i = 0; i < g.count; i++) {
        Symbol s = g.symbols[i];
        if ((s.info & 15) != 2) continue;
        if (s.section != g.text || s.addr % 4 || s.addr < cursor || s.addr > end ||
            !s.size || s.size > end - s.addr || s.size % 4)
            errx(1, "invalid guest function range");
        entry |= g.entry == s.addr;
        cursor = s.addr + s.size;
        for (uint64_t at = s.addr; at < cursor; at += 4)
            need += is_call(&g, at) ? STUB_BYTES : 0;
    }
    if (!entry) errx(1, "missing guest entry function");
    return need;
}

// Preserve code-section data between actual function symbols. Only issue a
// branch at a function's svc instruction, exactly as the assembly backend does.
// dst is the guest at address base. The stubs go to `out`, at address `place`.
static void emit(Guest g, byte *dst, uint64_t base, byte *out, uint64_t place,
                 uint64_t gate, uint64_t key) {
    memcpy(dst, g.bytes + g.ro.off, g.ro.file);
    memcpy(dst + g.rx.addr, g.bytes + g.rx.off, g.code_size);
    memcpy(dst + g.rw.addr, g.bytes + g.rw.off, g.rw.file);
    size_t stub = 0;
    for (size_t i = 0; i < g.count; i++) {
        Symbol s = g.symbols[i];
        if ((s.info & 15) != 2) continue;
        for (uint64_t at = s.addr; at < s.addr + s.size; at += 4) {
            if (!is_call(&g, at)) continue;
            uint64_t pc = place + stub, back = base + at + 4;
            const uint32_t code[] = {
                0xd53bd070, 0x927df210,       // mrs x16, TPIDRRO_EL0 and clear low bits
                adrp(pc + 8, key), 0xf9400231u | (((key & 4095) >> 3) << 10),
                0xf8716a10, 0xf9000200,      // load the frame and save x0
                adrp(pc + 24, back), 0x91000231u | ((back & 4095) << 10),
                0xf9004e11, branch(pc + 36, gate) // save return PC at +152, enter gate
            };
            _Static_assert(sizeof(code) == STUB_BYTES, "stub size");
            uint32_t word = branch(base + at, pc);
            memcpy(dst + at, &word, 4);
            memcpy(out + stub, code, sizeof(code));
            stub += sizeof(code);
        }
    }
}
