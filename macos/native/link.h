// SPDX-License-Identifier: Apache-2.0
// Link one Rattle program against the first-party runtime built into this driver.
// Only the guest segments and __LINKEDIT move. All libSystem fixups stay in the
// preceding native runtime. No system libraries, object files or archives are
// opened by this writer.
#include "guest.h"
#include <CommonCrypto/CommonDigest.h>
#include <arpa/inet.h>
#include <mach-o/loader.h>
#include <stdlib.h>

extern const byte runtime_start[] __asm("section$start$__TEXT$__rtemplate");
extern const byte runtime_end[] __asm("section$end$__TEXT$__rtemplate");
// The template: the driver's own, or a hosted compiler's runtime read from a file.
static const byte *template_at;
static size_t template_size;
typedef struct segment_command_64 Segment;
typedef struct section_64 MachSection;
typedef struct linkedit_data_command DataCommand;
typedef struct { uint64_t entry; int32_t gate, key; } Metadata;
// What the last link says to the checker: whether the stubs have their own segment, the offset of
// the first one, and the addresses of the gate and the key. They can't make a wrong file of the
// image pass. That the gate and the key are the runtime's is not claimed.
static uint64_t hint[4];

static void put32(byte *p, uint32_t v) {
    v = htonl(v);
    memcpy(p, &v, 4);
}

// One embedded SHA-256 CodeDirectory with CS_ADHOC | CS_LINKER_SIGNED.
// Format follows Apple's cs_blobs.h. The template is unsigned. Hash the final
// load commands and every page of the executable up to LC_CODE_SIGNATURE.
enum { BLOCK = 4096, HEADER = 88, HASHES = HEADER + 16 };
static size_t signature_size(size_t n) {
    return 20 + HASHES + 32 * (up(n, BLOCK) / BLOCK);
}

static void sign_image(byte *file, size_t n, size_t text_size) {
    byte *blob = file + n, *cd = blob + 20;
    size_t slots = up(n, BLOCK) / BLOCK;
    put32(blob, 0xfade0cc0); put32(blob+4, signature_size(n));
    put32(blob+8, 1); put32(blob+16, 20);
    put32(cd, 0xfade0c02); put32(cd+4, signature_size(n) - 20);
    put32(cd+8, 0x20400); put32(cd+12, 0x20002);
    put32(cd+16, HASHES); put32(cd+20, HEADER);
    put32(cd+28, slots); put32(cd+32, n);
    cd[36] = 32; cd[37] = 2; cd[39] = 12;
    put32(cd+76, text_size); // execSegLimit
    put32(cd+84, 1);         // CS_EXECSEG_MAIN_BINARY
    memcpy(cd + HEADER, "rattle-native", sizeof("rattle-native"));
    for (size_t i = 0; i < slots; i++) {
        size_t remain = n - i * BLOCK;
        CC_SHA256(file + i * BLOCK, (CC_LONG)(remain < BLOCK ? remain : BLOCK),
                  cd + HASHES + 32 * i);
    }
}

static void relocate(struct mach_header_64 *h, int64_t delta) {
    struct load_command *lc = (void *)(h + 1);
    for (unsigned i = 0; i < h->ncmds; i++, lc = (void *)((byte *)lc + lc->cmdsize)) {
        switch (lc->cmd) {
        case LC_DYLD_INFO_ONLY: {
            struct dyld_info_command *d = (void *)lc;
            if (d->rebase_off) d->rebase_off += delta;
            if (d->bind_off) d->bind_off += delta;
            if (d->weak_bind_off) d->weak_bind_off += delta;
            if (d->lazy_bind_off) d->lazy_bind_off += delta;
            if (d->export_off) d->export_off += delta;
            break;
        }
        case LC_SYMTAB: {
            struct symtab_command *s = (void *)lc;
            s->symoff += delta;
            s->stroff += delta;
            break;
        }
        case LC_DYSYMTAB: {
            struct dysymtab_command *s = (void *)lc;
            if (s->tocoff || s->modtaboff || s->extrefsymoff || s->extreloff || s->locreloff)
                errx(1, "unsupported runtime relocations");
            if (s->indirectsymoff) s->indirectsymoff += delta;
            break;
        }
        case LC_DATA_IN_CODE:
        case LC_FUNCTION_STARTS: {
            DataCommand *d = (void *)lc;
            if (d->dataoff) d->dataoff += delta;
            break;
        }
        case LC_SEGMENT_64: case LC_MAIN: case LC_LOAD_DYLIB: case LC_LOAD_DYLINKER:
        case LC_UUID: case LC_BUILD_VERSION: case LC_SOURCE_VERSION:
            break;
        default: errx(1, "unsupported runtime command 0x%x", lc->cmd);
        }
    }
}

static void map_segment(Segment *s, uint64_t vm, uint64_t off,
                        size_t mem, size_t file, size_t used) {
    s->vmaddr = vm; s->fileoff = off; s->vmsize = mem; s->filesize = file;
    MachSection *sec = (void *)(s + 1);
    sec->addr = vm; sec->offset = off; sec->size = used;
    if (s->nsects == 2) {
        if ((sec[1].flags & SECTION_TYPE) != S_ZEROFILL) errx(1, "missing runtime BSS");
        sec[1].addr = vm + used;
        sec[1].size = mem - used;
    }
}

// A hosted compiler's image is a table of jumps to its Rust bridge, then the program
// two 64 KiB pages on (compiler/backend/aarch64/hosted/src/{table,image}.rt). The
// prelinked runtime has the empty table in __RIMPORT, the names of the functions that
// it binds in __TEXT,__rnames, and their addresses in __DATA,__rbinds, in one order.
enum { TABLE_AT = 4096, TABLE_MAIN = 32, HOSTED = 2 * 65536 };
static const byte jump[] = {0x10,0,0,0x90, 0x10,0x02,0x40,0xf9, 0x00,0x02,0x1f,0xd6};

static void fill_table(byte *out, const byte *fixed, size_t size, uint64_t front,
                       const MachSection *table, const MachSection *names,
                       const MachSection *binds) {
    byte *at = out + table->offset + TABLE_AT;
    memcpy(at, fixed, TABLE_MAIN);
    uint64_t delta;
    memcpy(&delta, at + 24, 8);
    delta += front;
    memcpy(at + 24, &delta, 8);
    // Each entry is 0xf4, its name and a jump. The first byte that is not ends the table.
    for (size_t pos = TABLE_MAIN; pos < size && fixed[pos] == 0xf4;) {
        const byte *nul = memchr(fixed + pos, 0, size - pos);
        if (!nul) errx(1, "unexpected import table");
        const char *name = (const char *)fixed + pos + 1;
        size_t stub = up(nul - fixed + 1, 8), slot = 0;
        if (stub + sizeof(jump) > size || memcmp(fixed + stub, jump, sizeof(jump)))
            errx(1, "unexpected import table");
        const char *have = (const char *)out + names->offset, *last = have + names->size;
        while (have < last && strcmp(have, name)) have += strlen(have) + 1, slot++;
        if (have >= last || 8 * slot >= binds->size) errx(1, "the runtime does not bind %s", name);
        uint64_t pc = table->addr + TABLE_AT + stub, dest = binds->addr + 8 * slot;
        // adrp x16; ldr x16, [x16, #]; br x16
        uint32_t code[3] = {(adrp(pc, dest) & ~31u) | 16,
                            0xf9400210u | (uint32_t)((dest & 4095) >> 3) << 10, 0xd61f0200u};
        memcpy(at + stub, code, sizeof(code));
        pos = stub + sizeof(jump);
    }
}

static byte *link_image(Guest g, size_t *length, const byte *fixed, size_t fixed_size) {
    size_t data_file = up(g.rw.file ? g.rw.file : 1, PAGE_BYTES);
    size_t data_mem = up(g.rw.mem ? g.rw.mem : 1, PAGE_BYTES);
    // All stubs follow the code, or all of them go to a segment before the guest.
    size_t span = g.rw.addr - g.rx.addr;
    size_t need = stub_bytes(g);
    bool apart = need > span - g.code_size;
    size_t front = apart ? up(need, PAGE_BYTES) : 0;
    size_t extra = apart ? sizeof(Segment) + sizeof(MachSection) : 0;
    size_t payload = front + g.rw.addr + data_file;
    size_t cap = template_size + payload;
    byte *out = calloc(1, cap + signature_size(cap));
    if (!out) err(1, "allocate image");
    memcpy(out, template_at, template_size);
    struct mach_header_64 *h = (void *)out;
    Segment *ro = NULL, *rx = NULL, *rw = NULL, *edit = NULL, *text = NULL;
    MachSection *meta = NULL, *table = NULL, *names_of = NULL, *binds = NULL;
    byte *uuid = NULL;
    size_t first = template_size;
    struct load_command *lc = (void *)(h + 1);
    for (unsigned i = 0; i < h->ncmds; i++, lc = (void *)((byte *)lc + lc->cmdsize)) {
        if (lc->cmd == LC_UUID) uuid = ((struct uuid_command *)lc)->uuid;
        if (lc->cmd != LC_SEGMENT_64) continue;
        Segment *s = (void *)lc;
        if (!strcmp(s->segname, "__RRO")) ro = s;
        else if (!strcmp(s->segname, "__RTEXT")) rx = s;
        else if (!strcmp(s->segname, "__RDATA")) rw = s;
        else if (!strcmp(s->segname, "__LINKEDIT")) edit = s;
        else if (!strcmp(s->segname, "__TEXT")) text = s;
        else if (ro) errx(1, "unexpected segment following guest");
        MachSection *sec = (void *)(s + 1);
        for (unsigned j = 0; j < s->nsects; j++) {
            if (sec[j].offset && sec[j].offset < first) first = sec[j].offset;
            if (s == text && !strcmp(sec[j].sectname, "__rmeta")) meta = sec + j;
            if (s == text && !strcmp(sec[j].sectname, "__rnames")) names_of = sec + j;
            if (!strcmp(s->segname, "__RIMPORT")) table = sec + j;
            if (!strcmp(sec[j].sectname, "__rbinds")) binds = sec + j;
        }
    }
    if (!meta || meta->size != sizeof(Metadata) || !ro || !rx || !rw || !edit ||
        !text || !uuid || ro->nsects != 1 || rx->nsects != 1 || rw->nsects != 2 ||
        ro->initprot != 1 || rx->initprot != 5 || rw->initprot != 3 ||
        ro->maxprot != 1 || rx->maxprot != 5 || rw->maxprot != 3 ||
        !(ro->fileoff < rx->fileoff && rx->fileoff < rw->fileoff && rw->fileoff < edit->fileoff) ||
        edit->fileoff + edit->filesize != template_size ||
        sizeof(*h) + h->sizeofcmds + sizeof(DataCommand) + extra > first)
        errx(1, "incompatible embedded runtime");
    uint64_t base = ro->vmaddr, start = ro->fileoff;
    if (fixed ? !table || !names_of || !binds || table->size != HOSTED || table->addr + HOSTED != base
              : !!table)
        errx(1, "the runtime does not fit this kind of image");
    size_t new_edit = start + payload;
    relocate(h, (int64_t)new_edit - (int64_t)edit->fileoff);
    memset(out + start, 0, cap - start);
    memcpy(out + new_edit, template_at + edit->fileoff, edit->filesize);
    if (fixed) fill_table(out, fixed, fixed_size, front, table, names_of, binds);
    Metadata *m = (void *)(out + meta->offset);
    m->entry = front + g.entry;
    // `region` is where the runtime looks for the image, `moved` where the guest starts.
    uint64_t moved = base + front;
    byte *guest = out + start + front;
    byte *stubs = apart ? out + start : guest + g.rx.addr + g.code_size;
    uint64_t place = apart ? base : moved + g.rx.addr + g.code_size;
    hint[0] = apart;
    hint[1] = apart ? 0 : g.code_size;
    hint[2] = meta->addr + m->gate;
    hint[3] = meta->addr + m->key;
    emit(g, guest, moved, stubs, place, hint[2], hint[3]);
    size_t code = g.code_size + (apart ? 0 : need);
    map_segment(ro, moved, start + front, g.rx.addr, g.rx.addr, g.ro.file);
    map_segment(rx, moved + g.rx.addr, start + front + g.rx.addr, span, span, code);
    map_segment(rw, moved + g.rw.addr, start + front + g.rw.addr, data_mem, data_file, g.rw.file);
    edit->fileoff = new_edit;
    edit->vmaddr = moved + g.rw.addr + data_mem;
    size_t signed_bytes = up(new_edit + edit->filesize, 16);
    size_t sigbytes = signature_size(signed_bytes);
    *length = signed_bytes + sigbytes;
    edit->filesize = *length - new_edit;
    edit->vmsize = up(edit->filesize, PAGE_BYTES);
    if (apart) {
        byte *at = (byte *)ro, *end = (byte *)lc;
        memmove(at + extra, at, (size_t)(end - at));
        memset(at, 0, extra);
        Segment *added = (void *)at;
        *added = (Segment){LC_SEGMENT_64, (uint32_t)extra, "__RSTUBS", base, front, start, front, 5, 5, 1, 0};
        *(MachSection *)(added + 1) = (MachSection){"__text", "__RSTUBS", base, need, (uint32_t)start, 2,
            0, 0, S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS, 0, 0, 0};
        h->ncmds++;
        h->sizeofcmds += extra;
        lc = (void *)(end + extra);
        if (uuid > at) uuid += extra;
    }
    DataCommand *sig = (void *)lc;
    *sig = (DataCommand){LC_CODE_SIGNATURE, sizeof(*sig), signed_bytes, sigbytes};
    h->ncmds++;
    h->sizeofcmds += sizeof(*sig);
    byte digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(out, (CC_LONG)signed_bytes, digest);
    memcpy(uuid, digest, 16);
    uuid[6] = (uuid[6] & 15) | 0x50;
    uuid[8] = (uuid[8] & 63) | 0x80;
    sign_image(out, signed_bytes, text->filesize);
    return out;
}
