// SPDX-License-Identifier: Apache-2.0
/* Prints what read, close, fstat and getsockname answer and which bytes they write,
   and what write, pread and pwrite answer to a count above 2^31.
   One source, three programs:
     Linux     asks the kernel. linux.txt has its lines.
     Mac       asks gate.s and shim.c, as a compiled Rattle program does. Same lines
               but for the three that test_replies.py names.
     -DDIRECT  asks libSystem for these calls. darwin.txt has its lines.
   Each destination lies in a block between two pages without access. A call is
   repeated at four places in the block and with three fill bytes, so any byte
   that it writes shows. It makes its files in the working directory. */
#include <stdint.h>
#ifdef DIRECT
#include <errno.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

typedef uint64_t u64;
#define PTR(p) ((u64)(uintptr_t)(p))

/* The Linux numbers of the calls, also on the Mac. */
enum { UNLINKAT = 35, FTRUNCATE = 46, OPENAT = 56, CLOSE = 57, PIPE2 = 59, LSEEK = 62, READ = 63,
       WRITE = 64, PREAD = 67, PWRITE = 68, FSTAT = 80, EXIT = 94, SOCKET = 198, SOCKETPAIR = 199, BIND = 200,
       GETSOCKNAME = 204, MMAP = 222 };
enum { NONBLOCK = 04000, HERE = -100 };

static int64_t ask(u64 n, u64 a, u64 b, u64 c, u64 d, u64 e, u64 f) {
    register u64 x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    register u64 x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    register u64 x8 __asm__("x8") = n;
    __asm__ volatile(
#ifdef __linux__
        "svc #0"
#else /* The stub that compiler/cli/src/macos.rt puts for each svc. */
        "mrs x16, TPIDRRO_EL0\n and x16, x16, #0xfffffffffffffff8\n"
        "adrp x17, _rat_key_offset@PAGE\n ldr x17, [x17, _rat_key_offset@PAGEOFF]\n"
        "ldr x16, [x16, x17]\n str x0, [x16]\n adr x17, 1f\n str x17, [x16, #152]\n"
        "b _rat_gate\n1:"
#endif
        : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8)
        : "x16", "x17", "cc", "memory");
    return (int64_t)x0;
}

#ifdef DIRECT
enum { STATUS = sizeof(struct stat), WORD = sizeof(socklen_t) };
_Static_assert(sizeof(read(0, 0, 0)) == 8, "read gives a ssize_t");
_Static_assert(sizeof(close(0)) == 4 && sizeof(fstat(0, 0)) == 4 && sizeof(getsockname(0, 0, 0)) == 4,
               "the others give an int");
static int64_t reply(u64 n, u64 a, u64 b, u64 c) {
    int64_t r = n == READ ? read((int)a, (void *)b, c) : n == CLOSE ? close((int)a)
        : n == WRITE ? write((int)a, (void *)b, c) : n == PREAD ? pread((int)a, (void *)b, c, 0)
        : n == PWRITE ? pwrite((int)a, (void *)b, c, 0)
        : n == FSTAT ? fstat((int)a, (void *)b) : getsockname((int)a, (void *)b, (void *)c);
    return r == -1 ? -errno : r;
}
#else
enum { STATUS = 128, WORD = 4 };
static int64_t reply(u64 n, u64 a, u64 b, u64 c) { return ask(n, a, b, c, 0, 0, 0); }
#endif

static char line[4096];
static unsigned used;
static void put(const char *s) { while (*s) line[used++] = *s++; }
static void put_number(int64_t n, unsigned base) {
    char digits[24];
    unsigned at = 0;
    u64 rest = n < 0 ? -(u64)n : (u64)n;
    if (n < 0) put("-");
    do digits[at++] = "0123456789abcdef"[rest % base]; while (rest /= base);
    while (at) line[used++] = digits[--at];
}
static void flush(void) {
    line[used++] = '\n';
    ask(WRITE, 1, PTR(line), used, 0, 0, 0);
    used = 0;
}
static __attribute__((noreturn)) void stop(int status) {
    for (;;) ask(EXIT, status, 0, 0, 0, 0, 0);
}
/* For the calls that prepare a case. */
static u64 must(const char *what, int64_t r) {
    if (r >= 0) return r;
    put("cannot "); put(what); put(": "); put_number(r, 10);
    flush();
    stop(2);
}

#ifndef PLACES
#define PLACES 4 /* 2 leaves out the ones that end where the block does */
#endif
enum { BLOCK = 1 << 16, FILLS = 3 };
static const uint8_t fills[FILLS] = {0xa5, 0x5a, 0x3c};
static uint8_t *block, written[BLOCK], value[BLOCK];

/* What one case hands to a call, and a function that opens its descriptor. */
enum fault { SOUND, NO_BUFFER, NO_ACCESS, NO_LENGTH };
struct asked {
    u64 call;
    u64 (*open)(void);
    unsigned room; /* bytes of the destination */
    u64 count;     /* the count, or getsockname's length, which is a second destination */
    enum fault fault;
};
static int hide_port;
static int fresh[2]; /* closed after each call */

/* Prints a destination: the range that was written and its bytes. */
static void put_written(const char *what, unsigned at, unsigned room, int bytes) {
    unsigned low = 0, high = room;
    while (low < room && !written[at + low]) ++low;
    while (high > low && !written[at + high - 1]) --high;
    if (low == high) return;
    put(", "); put(what); put(" "); put_number(low, 10); put("-"); put_number(high - 1, 10);
    for (unsigned i = low; i < high; ++i)
        if (!written[at + i]) { put(" with a gap at "); put_number(i, 10); }
    if (!bytes) return;
    put(" =");
    for (unsigned i = low; i < high; ++i) {
        if (hide_port && (i == 2 || i == 3)) { put(" pp"); continue; } /* the system chose it */
        put(value[at + i] < 16 ? " 0" : " ");
        put_number(value[at + i], 16);
    }
}

static unsigned number(const uint8_t *p, unsigned size) {
    unsigned n = 0;
    while (size--) n = n << 8 | p[size];
    return n;
}

/* Prints the fields that both systems must agree on. A pipe's or socket's
   permissions and links are its system's own. */
static void put_status(const uint8_t *p) {
    unsigned mode, links;
    u64 size;
#ifdef DIRECT
    const struct stat *s = (const void *)p;
    mode = s->st_mode; links = s->st_nlink; size = s->st_size;
#else
    mode = number(p + 16, 4); links = number(p + 20, 4);
    size = (u64)number(p + 52, 4) << 32 | number(p + 48, 4);
#endif
    put(", type "); put_number(mode >> 12, 8);
    if (mode >> 12 != 8) return;
    put(" mode "); put_number(mode & 4095, 8);
    put(" links "); put_number(links, 10);
    put(" size "); put_number(size, 10);
}

static void check(const char *name, struct asked it) {
    static char first[sizeof line];
    unsigned length = 0;
    int word = it.call == GETSOCKNAME && it.fault != NO_LENGTH;
    for (unsigned place = 0; place < PLACES; ++place) {
        unsigned size = it.room + (word ? WORD : 0);
        unsigned start = place == 0 ? 0 : place == 1 ? 20481 : BLOCK - size;
        int before = word && (place == 1 || place == 2); /* the length comes first */
        unsigned buffer = start + (before ? WORD : 0), length_at = before ? start : start + it.room;
        int64_t result = 0;
        for (unsigned i = 0; i < BLOCK; ++i) written[i] = 0;
        for (unsigned round = 0; round < FILLS; ++round) {
            fresh[0] = fresh[1] = -1;
            u64 fd = it.open();
            for (unsigned i = 0; i < BLOCK; ++i) block[i] = fills[round];
            uint8_t given[WORD];
            for (unsigned i = 0; word && i < WORD; ++i)
                block[length_at + i] = given[i] = (uint8_t)(it.count >> 8 * i);
            u64 to = it.fault == NO_BUFFER ? 0 : PTR(it.fault == NO_ACCESS ? block + BLOCK : block + buffer);
            u64 third = it.call != GETSOCKNAME ? it.count : word ? PTR(block + length_at) : 0;
            int64_t r = reply(it.call, fd, to, third);
            if (round && r != result) put("another answer with another fill: ");
            result = r;
            for (unsigned i = 0; i < BLOCK; ++i) {
                int own = word && i >= length_at && i < length_at + WORD;
                if (block[i] == (own ? given[i - length_at] : fills[round])) continue;
                written[i] = 1;
                value[i] = block[i];
            }
            for (int i = 0; i < 2; ++i) if (fresh[i] >= 0) ask(CLOSE, fresh[i], 0, 0, 0, 0, 0);
        }
        put(name); put(": "); put_number(result, 10);
        put_written("bytes", buffer, it.room, it.call != FSTAT);
        if (it.call == FSTAT && !result) put_status(value + buffer);
        if (word && result == 0) { put(", length "); put_number(number(block + length_at, WORD), 10); }
        else if (word) put_written("length", length_at, WORD, 1);
        for (unsigned i = 0; i < BLOCK; ++i) {
            if (!written[i] || (i >= start && i < start + size)) continue;
            put(", OUTSIDE at "); put_number((int64_t)i - buffer, 10);
            break;
        }
        line[used] = 0;
        int same = place && used == length;
        for (unsigned i = 0; same && i < length; ++i) same = line[i] == first[i];
        if (place && !same) { put(" (at place "); put_number(place, 10); put(")"); }
        if (!place) for (length = 0; length < used; ++length) first[length] = line[length];
        if (same) used = 0; else flush();
    }
}

/* The descriptors. `kept` ones stay open, so that a repeated fstat gets the same bytes. */
static int big, small, folder, quiet[2], pair[2], named, inet, inet6, plain, gone;
#define KEPT(name) static u64 a_##name(void) { return name; }
KEPT(big) KEPT(folder) KEPT(named) KEPT(inet) KEPT(inet6) KEPT(plain) KEPT(gone)
static u64 quiet_pipe(void) { return quiet[0]; }
static u64 writing_end(void) { return quiet[1]; }
static u64 quiet_socket(void) { return pair[0]; }
static u64 never_opened(void) { return 1000; }
static u64 minus_one(void) { return 0xffffffff; }
static u64 minus_two(void) { return 0xfffffffe; } /* Darwin's AT_FDCWD */
static u64 minus_hundred(void) { return (uint32_t)HERE; } /* Linux's */
static u64 high_half(u64 fd) { return fd | 0xdeadbeefull << 32; } /* which an int leaves open */
static u64 high_big(void) { return high_half(big); }
static u64 high_named(void) { return high_half(named); }

static u64 hello_pipe(void) {
    must("make a pipe", ask(PIPE2, PTR(fresh), NONBLOCK, 0, 0, 0, 0));
    must("fill a pipe", ask(WRITE, fresh[1], PTR("hello"), 5, 0, 0, 0));
    return fresh[0];
}
static u64 high_pipe(void) { return high_half(hello_pipe()); }
static u64 ended_pipe(void) {
    must("make a pipe", ask(PIPE2, PTR(fresh), NONBLOCK, 0, 0, 0, 0));
    ask(CLOSE, fresh[1], 0, 0, 0, 0, 0);
    fresh[1] = -1;
    return fresh[0];
}
static u64 small_at(unsigned at) {
    must("seek", ask(LSEEK, small, at, 0, 0, 0, 0));
    return small;
}
static u64 small_near_end(void) { return small_at(3); }
static u64 small_end(void) { return small_at(5); }

/* It takes any count and looks at no byte. */
static u64 nowhere(void) {
    return fresh[0] = must("open", ask(OPENAT, HERE, PTR("/dev/null"), 1, 0, 0, 0));
}

/* close ends these itself. */
static u64 opened(const char *path) { return must("open", ask(OPENAT, HERE, PTR(path), 0, 0, 0, 0)); }
static u64 new_file(void) { return opened("small"); }
static u64 new_folder(void) { return opened("."); }
static u64 new_pipe(void) { hello_pipe(); u64 fd = fresh[0]; fresh[0] = -1; return fd; }
static u64 new_socket(void) { return must("make a socket", ask(SOCKET, 1, 1, 0, 0, 0, 0)); }
static u64 high_file(void) { return high_half(new_file()); }

static int create(const char *path) {
    return must("create a file", ask(OPENAT, HERE, PTR(path), 0302, 0640, 0, 0));
}

static void prepare(void) {
    /* Linux refuses a count that would end past the program's addresses, so keep room for it. */
    u64 map = must("map", ask(MMAP, 0, 3 * BLOCK + (1ull << 31), 0, 0x22, -1, 0));
    block = (uint8_t *)map + BLOCK;
    must("open the block", ask(MMAP, map + BLOCK, BLOCK, 3, 0x32, -1, 0));
    big = create("big");
    must("extend a file", ask(FTRUNCATE, big, 5ull << 30, 0, 0, 0, 0));
    small = create("small");
    must("write a file", ask(WRITE, small, PTR("hello"), 5, 0, 0, 0));
    folder = opened(".");
    must("make a pipe", ask(PIPE2, PTR(quiet), NONBLOCK, 0, 0, 0, 0));
    must("make a pair", ask(SOCKETPAIR, 1, 1 | NONBLOCK, 0, PTR(pair), 0, 0));
    named = new_socket();
    static const uint8_t path[] = {1, 0, 'n', 'a', 'm', 'e', 0};
    must("bind a path", ask(BIND, named, PTR(path), sizeof path, 0, 0, 0));
    inet = must("make a socket", ask(SOCKET, 2, 1, 0, 0, 0, 0));
    /* A fixed address and port, and only on this machine. */
    static const uint8_t local[16] = {2, 0, 0, 0, 127, 0, 0, 1};
    must("bind an address", ask(BIND, inet, PTR(local), sizeof local, 0, 0, 0));
    inet6 = must("make a socket", ask(SOCKET, 10, 1, 0, 0, 0, 0));
    plain = must("make a socket", ask(SOCKET, 2, 1, 0, 0, 0, 0));
    gone = opened("small");
    ask(CLOSE, gone, 0, 0, 0, 0, 0);
}

#ifdef __linux__
#define BEGIN _start
#else
#define BEGIN begin
#endif
__attribute__((noreturn)) void BEGIN(void) {
    prepare();
#define CASE(name, ...) check(name, (struct asked){__VA_ARGS__})
    CASE("read 5 of 5 bytes in a pipe", READ, hello_pipe, 5, 5);
    CASE("read 3 of 5 bytes in a pipe", READ, hello_pipe, 3, 3);
    CASE("read 64 with 5 in a pipe", READ, hello_pipe, 64, 64);
    CASE("read 0 with 5 in a pipe", READ, hello_pipe, 64, 0);
    CASE("read 2^31 + 64 with 5 in a pipe", READ, hello_pipe, 64, (1ull << 31) + 64);
    CASE("read 64 with 2 left in a file", READ, small_near_end, 64, 64);
    CASE("read 2^31 + 64 with 2 left in a file", READ, small_near_end, 64, (1ull << 31) + 64);
    CASE("read at the end of a file", READ, small_end, 64, 64);
    CASE("read from a pipe without a writer", READ, ended_pipe, 64, 64);
    CASE("read, high half of the descriptor set", READ, high_pipe, 64, 64);
    /* The shim takes another way for 128 bytes or more. */
    CASE("read 64 from a descriptor never opened", READ, never_opened, 64, 64);
    CASE("read 4096 from a descriptor never opened", READ, never_opened, 4096, 4096);
    CASE("read 64 from a closed descriptor", READ, a_gone, 64, 64);
    CASE("read 4096 from a closed descriptor", READ, a_gone, 4096, 4096);
    CASE("read from descriptor -1", READ, minus_one, 64, 64);
    CASE("read from the writing end of a pipe", READ, writing_end, 64, 64);
    CASE("read 64 from an empty pipe", READ, quiet_pipe, 64, 64);
    CASE("read 4096 from an empty pipe", READ, quiet_pipe, 4096, 4096);
    CASE("read from an empty socket", READ, quiet_socket, 64, 64);
    CASE("read from a socket without a peer", READ, a_plain, 64, 64);
    CASE("read from a folder", READ, a_folder, 64, 64);
    CASE("read to a null pointer", READ, hello_pipe, 0, 64, NO_BUFFER);
    CASE("read to memory without access", READ, hello_pipe, 0, 64, NO_ACCESS);
    CASE("read a count of -1", READ, hello_pipe, 64, -1);

    CASE("write 2^31 + 64 to nowhere", WRITE, nowhere, 64, (1ull << 31) + 64);
    CASE("pwrite 2^31 + 64 to nowhere", PWRITE, nowhere, 64, (1ull << 31) + 64);
    CASE("pread 2^31 + 64 with 5 in a file", PREAD, small_end, 64, (1ull << 31) + 64);

    CASE("close a file", CLOSE, new_file);
    CASE("close a folder", CLOSE, new_folder);
    CASE("close a pipe", CLOSE, new_pipe);
    CASE("close a socket", CLOSE, new_socket);
    CASE("close, high half of the descriptor set", CLOSE, high_file);
    CASE("close again", CLOSE, a_gone);
    CASE("close a descriptor never opened", CLOSE, never_opened);
    CASE("close descriptor -1", CLOSE, minus_one);
    CASE("close descriptor -2", CLOSE, minus_two);
    CASE("close descriptor -100", CLOSE, minus_hundred);

    CASE("fstat a file of 5 GiB", FSTAT, a_big, STATUS);
    CASE("fstat a folder", FSTAT, a_folder, STATUS);
    CASE("fstat a pipe", FSTAT, quiet_pipe, STATUS);
    CASE("fstat a socket", FSTAT, quiet_socket, STATUS);
    CASE("fstat, high half of the descriptor set", FSTAT, high_big, STATUS);
    CASE("fstat a closed descriptor", FSTAT, a_gone, STATUS);
    CASE("fstat a descriptor never opened", FSTAT, never_opened, STATUS);
    CASE("fstat descriptor -1", FSTAT, minus_one, STATUS);
    CASE("fstat descriptor -2", FSTAT, minus_two, STATUS);
    CASE("fstat descriptor -100", FSTAT, minus_hundred, STATUS);
    CASE("fstat to a null pointer", FSTAT, a_big, 0, 0, NO_BUFFER);

#define NAME(name, open, room) CASE(name ", room for " #room, GETSOCKNAME, open, room, room)
    NAME("getsockname of a socket without a name", quiet_socket, 128);
    NAME("getsockname of a socket without a name", quiet_socket, 2);
    NAME("getsockname of a socket without a name", quiet_socket, 1);
    NAME("getsockname of a socket without a name", quiet_socket, 0);
    NAME("getsockname of a path", a_named, 128);
    NAME("getsockname of a path", a_named, 7);
    NAME("getsockname of a path", a_named, 6);
    NAME("getsockname of a path", a_named, 1);
    hide_port = 1;
    NAME("getsockname of an IPv4 address", a_inet, 128);
    NAME("getsockname of an IPv4 address", a_inet, 16);
    NAME("getsockname of an IPv4 address", a_inet, 15);
    NAME("getsockname of an IPv4 address", a_inet, 3);
    NAME("getsockname of an IPv4 address", a_inet, 0);
    hide_port = 0;
    NAME("getsockname of an unbound IPv6 socket", a_inet6, 128);
    NAME("getsockname of an unbound IPv6 socket", a_inet6, 27);
    NAME("getsockname, high half of the descriptor set", high_named, 128);
    NAME("getsockname of a closed descriptor", a_gone, 128);
    NAME("getsockname of a descriptor never opened", never_opened, 128);
    NAME("getsockname of descriptor -1", minus_one, 128);
    NAME("getsockname of a file", a_big, 128);
    NAME("getsockname of a pipe", quiet_pipe, 128);
    CASE("getsockname to a null pointer", GETSOCKNAME, a_named, 0, 128, NO_BUFFER);
    CASE("getsockname to a null pointer, room for 0", GETSOCKNAME, a_named, 0, 0, NO_BUFFER);
    CASE("getsockname without a length", GETSOCKNAME, a_named, 128, 0, NO_LENGTH);
    CASE("getsockname, a length of -1", GETSOCKNAME, a_named, 128, 0xffffffff);
    stop(0);
}
#ifndef __linux__
const u64 rat_entry = (u64)BEGIN;
#endif
