// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Runs the table runtime's AArch64 listings, as `to_gas.py` turns them into assembly, on an AArch64
// Linux machine. Built with -DREAL it runs the stubs and the runtime's pure procedures, and with
// -DSYNTHETIC the procedures of `antt/src/Tests.antt`, which use every form of the language.
//
// The comments give what x86-64 does, which the listings must also do: the C code here is that, and
// each test compares it with the listing's result.

#define _GNU_SOURCE
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;

// What the listings refer to. The cache's address and size, and the routine that aborts.
u64 cache_settings[2] __asm__("_settings");
extern char built_in_constants[] __asm__("_table_built_in");
extern void *table_addresses[] __asm__("_table_addresses");
void overflow_routine(void) __asm__("_overflow");

static sigjmp_buf abort_env;

void overflow_routine(void) { siglongjmp(abort_env, 1); }

// Calls a listing as compiled code does: arguments in x0 to x3, and the result in x9.
u64 call_table(void *routine, u64 a, u64 b, u64 c, u64 d);
// The same, on another stack.
u64 call_on_stack(void *routine, void *top, u64 a, u64 b, u64 c, u64 d);

__asm__(
    ".text\n"
    ".balign 4\n"
    ".global call_table\n"
    "call_table:\n"
    "  stp x29, x30, [sp, #-16]!\n"
    "  mov x16, x0\n"
    "  mov x0, x1\n"
    "  mov x1, x2\n"
    "  mov x2, x3\n"
    "  mov x3, x4\n"
    "  blr x16\n"
    "  mov x0, x9\n"
    "  ldp x29, x30, [sp], #16\n"
    "  ret\n"
    ".global call_on_stack\n"
    "call_on_stack:\n"
    "  stp x29, x30, [sp, #-16]!\n"
    "  mov x29, sp\n"
    "  mov x16, x0\n"
    "  mov sp, x1\n"
    "  mov x0, x2\n"
    "  mov x1, x3\n"
    "  mov x2, x4\n"
    "  mov x3, x5\n"
    "  blr x16\n"
    "  mov x0, x9\n"
    "  mov sp, x29\n"
    "  ldp x29, x30, [sp], #16\n"
    "  ret\n");

static int failures;
static int checks;

#define CHECK(condition, ...)                                         \
    do {                                                              \
        checks++;                                                     \
        if (!(condition)) {                                           \
            failures++;                                               \
            printf("FAIL %s:%d: ", __FILE__, __LINE__);               \
            printf(__VA_ARGS__);                                      \
            printf("\n");                                             \
        }                                                             \
    } while (0)

static u64 random_state = 0x123456789abcdefULL;

static u64 random_word(void) {
    random_state ^= random_state << 13;
    random_state ^= random_state >> 7;
    random_state ^= random_state << 17;
    return random_state;
}

// A number that is often small or at the edge, as a test wants.
static u64 interesting(void) {
    u64 r = random_word();
    switch (r % 8) {
    case 0: return r >> 60;
    case 1: return 0;
    case 2: return ~0ULL - (r >> 61);
    case 3: return (r >> 8) & 0xFFFF;
    case 4: return r >> 32;
    default: return r;
    }
}

static u64 load_u(const u8 *at, int size) {
    u64 v = 0;
    memcpy(&v, at, size);
    return v;
}

static u64 get64(const u8 *at) { return load_u(at, 8); }
static u64 get16(const u8 *at) { return load_u(at, 2); }

// Runs a listing. It sets `*aborted` if the listing reached the routine that aborts.
static u64 run(int listing, u64 a, u64 b, u64 c, u64 d, int *aborted) {
    if (sigsetjmp(abort_env, 0)) {
        *aborted = 1;
        return 0;
    }
    *aborted = 0;
    return call_table(table_addresses[listing], a, b, c, d);
}

static u64 run_ok(int listing, u64 a, u64 b, u64 c, u64 d) {
    int aborted;
    u64 result = run(listing, a, b, c, d, &aborted);
    CHECK(!aborted, "listing %d aborted", listing);
    return result;
}

// ## Real

#ifdef REAL

extern void read_variant(void) __asm__("_table_read_variant");
extern void write_tag(void) __asm__("_table_write_tag");

// The format of `recipes/src/format.rs`.
#define FLAGS (-13)
#define TAG_SIZE (-15)
#define FIELD_COUNT (-10)
#define NICHE_OFFSET (-24)
#define FIRST_OFFSET (-48)
#define ENUM 4
#define EXPLICIT 8

// A type's table, with its fields' words below it.
typedef struct {
    u8 *memory;
    u8 *table;
    u8 *shifted;  // the table less 8 bytes for each field
} Type;

static Type make_type(u8 flags, u8 tag_size, u16 field_count, u64 niche_offset, u64 first_tag,
                      u16 lowest, u16 tagged, u16 untagged) {
    Type t;
    t.memory = calloc(1, 4096);
    t.table = t.memory + 2048;
    t.table[FLAGS] = flags;
    t.table[TAG_SIZE] = tag_size;
    memcpy(t.table + FIELD_COUNT, &field_count, 2);
    memcpy(t.table + NICHE_OFFSET, &niche_offset, 8);
    t.shifted = t.table - 8 * (u64)field_count;
    memcpy(t.shifted + FIRST_OFFSET, &first_tag, 8);
    memcpy(t.shifted + FIRST_OFFSET - 8, &lowest, 2);
    memcpy(t.shifted + FIRST_OFFSET - 6, &tagged, 2);
    memcpy(t.shifted + FIRST_OFFSET - 4, &untagged, 2);
    return t;
}

static u64 mask_of_size(int size) {
    switch (size) {
    case 1: return 0xFF;
    case 2: return 0xFFFF;
    case 4: return 0xFFFFFFFF;
    case 8: return ~0ULL;
    default: return 0;
    }
}

// x86-64's `READ_VARIANT` for a type with no explicit discriminants.
static u64 ref_read_variant(const Type *t, const u8 *value) {
    u8 flags = t->table[FLAGS];
    if (!(flags & ENUM)) return 0;
    const u8 *tag_at = value + get64(t->table + NICHE_OFFSET);
    int size = t->table[TAG_SIZE];
    u64 tag = (size == 8 || size == 4 || size == 2 || size == 1) ? load_u(tag_at, size) : 0;
    u64 mask = mask_of_size(size);
    u64 r = (tag - get64(t->shifted + FIRST_OFFSET)) & mask;
    u64 candidate = get16(t->shifted + FIRST_OFFSET - 8) + r;
    u64 untagged = get16(t->shifted + FIRST_OFFSET - 4);
    u64 tagged = get16(t->shifted + FIRST_OFFSET - 6);
    return r < tagged ? candidate : untagged;
}

// x86-64's `WRITE_TAG` for a type with no explicit discriminants.
static void ref_write_tag(const Type *t, u8 *value, u64 variant) {
    int size = t->table[TAG_SIZE];
    if (size == 0) return;
    u8 *tag_at = value + get64(t->table + NICHE_OFFSET);
    u64 untagged = get16(t->shifted + FIRST_OFFSET - 4);
    if (variant == untagged) return;
    u64 v = variant - get16(t->shifted + FIRST_OFFSET - 8);
    if (v >= get16(t->shifted + FIRST_OFFSET - 6)) return;
    u64 tag = get64(t->shifted + FIRST_OFFSET) + v;
    if (size == 8 || size == 4 || size == 2 || size == 1) memcpy(tag_at, &tag, size);
}

static void test_read_variant(void) {
    int sizes[] = {0, 1, 2, 4, 8};
    for (int round = 0; round < 400; round++) {
        int size = sizes[random_word() % 5];
        u16 fields = random_word() % 6;
        u64 niche = random_word() % 24;
        u16 tagged = 1 + random_word() % 5;
        u16 lowest = random_word() % 4;
        u16 untagged = random_word() % 9;
        u64 first = (round % 3 == 0) ? 0 : random_word() >> (random_word() % 64);
        u8 flags = (round % 7 == 0) ? 0 : ENUM;
        Type t = make_type(flags, size, fields, niche, first, lowest, tagged, untagged);
        u8 value[64];
        for (int i = 0; i < 64; i++) value[i] = random_word();
        // A tag that is the first one, some more, or anything.
        if (size > 0 && round % 2 == 0) {
            u64 tag = first + (random_word() % 8);
            memcpy(value + niche, &tag, size);
        }
        u64 expected = ref_read_variant(&t, value);
        u64 result = call_table((void *)read_variant, (u64)t.table, (u64)value, 0, 0);
        CHECK(result == expected, "read_variant size %d: %llu, expected %llu", size,
              (unsigned long long)result, (unsigned long long)expected);
        free(t.memory);
    }
}

static void test_write_tag(void) {
    int sizes[] = {0, 1, 2, 4, 8};
    for (int round = 0; round < 400; round++) {
        int size = sizes[random_word() % 5];
        u16 fields = random_word() % 6;
        u64 niche = random_word() % 24;
        u16 tagged = 1 + random_word() % 5;
        u16 lowest = random_word() % 4;
        u16 untagged = random_word() % 9;
        u64 first = (round % 3 == 0) ? 0 : random_word() >> (random_word() % 64);
        Type t = make_type(ENUM, size, fields, niche, first, lowest, tagged, untagged);
        u8 value[64], expected_value[64];
        for (int i = 0; i < 64; i++) value[i] = random_word();
        memcpy(expected_value, value, 64);
        u64 variant = (random_word() % 3 == 0) ? lowest + random_word() % (tagged + 2) : untagged;
        ref_write_tag(&t, expected_value, variant);
        call_table((void *)write_tag, (u64)t.table, (u64)value, variant, 0);
        CHECK(memcmp(value, expected_value, 64) == 0, "write_tag size %d variant %llu", size,
              (unsigned long long)variant);
        free(t.memory);
    }
}

// An enum with explicit discriminants keeps them in its recipe. `WRITE_TAG` finds the discriminant of a
// variant there.
static void test_write_tag_explicit(void) {
    for (int round = 0; round < 200; round++) {
        int sizes[] = {1, 2, 4, 8};
        int size = sizes[random_word() % 4];
        u8 *memory = calloc(1, 8192);
        u8 *recipe = memory + 4096;
        u8 *table = memory + 1024;
        table[FLAGS] = ENUM | EXPLICIT;
        table[TAG_SIZE] = size;
        u64 niche = random_word() % 16;
        memcpy(table + NICHE_OFFSET, &niche, 8);
        // The table leads to its recipe by a distance, or by a 48-bit address.
        int simple = (round % 4) < 2;
        if (simple) {
            u64 distance = table - recipe;  // may wrap; the code subtracts it
            memcpy(table + 8, &distance, 8);
            u64 zero = 0;
            memcpy(table + 0, &zero, 8);
        } else {
            u64 head = ((u64)recipe) | (random_word() & 0xFFFF000000000000ULL);
            memcpy(table + 0, &head, 8);
        }
        // The recipe: flags at 16, positions of rows at 20, and rows.
        u16 repr = (round % 3 == 0) ? 1 : 2 + random_word() % 3;
        memcpy(recipe + 16, &repr, 2);
        u64 variant = random_word() % 3;
        u16 position = 40 + random_word() % 8;
        memcpy(recipe + 20 + 2 * variant, &position, 2);
        u8 *row = recipe + 2 * (u64)position;
        u16 row_length = random_word() % 5;
        memcpy(row + 2, &row_length, 2);
        u64 discriminant = random_word() >> (random_word() % 56);
        memcpy(row + 2 * (u64)row_length + 4, &discriminant, 8);
        u8 value[64], expected_value[64];
        for (int i = 0; i < 64; i++) value[i] = random_word();
        memcpy(expected_value, value, 64);
        u64 tag = repr < 2 ? variant : discriminant;
        memcpy(expected_value + niche, &tag, size);
        call_table((void *)write_tag, (u64)table, (u64)value, variant, 0);
        CHECK(memcmp(value, expected_value, 64) == 0, "write_tag explicit, size %d repr %d", size,
              repr);
        free(memory);
    }
}

#endif

// ## Synthetic

#ifdef SYNTHETIC

// The runtime's pure procedures, which are 46 to 50 of the names of `Tests.antt`.
#define ALIGNED 46
#define MASK_OF 47
#define WRAPPING_SUM 48
#define FROM_ZERO 49
#define PREFERS_THE_END 50

static u64 ref_aligned(u64 n, u64 align) { return n + (align - n % align) % align; }

static u64 ref_mask_of(u64 size) {
    return size == 0 ? 0 : size == 1 ? 0xFF : size == 2 ? 0xFFFF : size == 4 ? 0xFFFFFFFF : ~0ULL;
}

static u64 ref_wrapping_sum(u64 a, u64 b, u64 mask) {
    if (mask - a < b) return b - (mask - a) - 1;
    return a + b;
}

static u64 ref_from_zero(u64 n, u64 mask) { return n <= mask / 2 ? n : mask - n + 1; }

static u64 ref_prefers_the_end(u64 start, u64 count, u64 mask, u64 wanted) {
    u64 first_valid = ref_wrapping_sum(start, count, mask);
    u64 last_valid = ref_wrapping_sum(start, mask, mask);
    if (wanted == 1) {
        if (first_valid == 0 && last_valid == 1) return 0;
        u64 last = ref_wrapping_sum(start, count - 1, mask);
        last = ref_from_zero(last, mask);
        start = ref_from_zero(start, mask);
        return last <= start;
    }
    if (last_valid < first_valid) return 0;
    if (last_valid <= mask - first_valid) return wanted <= first_valid;
    return mask - last_valid < wanted - 1;
}

static void test_real_procedures(void) {
    for (int round = 0; round < 2000; round++) {
        u64 n = interesting(), align = 1 + (interesting() >> 1) % 1000003;
        if (round % 5 == 0) n %= 100000;
        // The procedure calls other procedures.
        CHECK(run_ok(ALIGNED, n, align, 0, 0) == ref_aligned(n, align), "aligned %llu %llu",
              (unsigned long long)n, (unsigned long long)align);
        u64 sizes[] = {0, 1, 2, 4, 8, 3, 16};
        u64 size = sizes[round % 7];
        CHECK(run_ok(MASK_OF, size, 0, 0, 0) == ref_mask_of(size), "mask_of %llu",
              (unsigned long long)size);
        u64 mask = ref_mask_of(sizes[1 + round % 4]);
        if (round % 11 == 0) mask = ~0ULL;
        u64 a = interesting() % (mask == ~0ULL ? ~0ULL : mask + 1), b = interesting() % 300;
        if (round % 3 == 0) b = interesting() % (mask == ~0ULL ? ~0ULL : mask + 1);
        CHECK(run_ok(WRAPPING_SUM, a, b, mask, 0) == ref_wrapping_sum(a, b, mask), "wrapping_sum");
        CHECK(run_ok(FROM_ZERO, a, mask, 0, 0) == ref_from_zero(a, mask), "from_zero");
        u64 count = 1 + b % 20, wanted = round % 4;
        CHECK(run_ok(PREFERS_THE_END, a, count, mask, wanted) ==
                  ref_prefers_the_end(a, count, mask, wanted),
              "prefers_the_end %llu %llu %llu %llu", (unsigned long long)a,
              (unsigned long long)count, (unsigned long long)mask, (unsigned long long)wanted);
    }
}


static const u64 K = 0x9E3779B97F4A7C15ULL;

static u64 ref_arith(u64 a, u64 b, u64 c) {
    return a + b * c - 3 + a * 8 + 70000 * b - 100000 + (a + 8192) - 4096 + 4095 - 65536 + a * 3 + 1 -
           (b - c);
}

static u64 ref_division(u64 a, u64 b) {
    return (a / b) + (a % b) * 3 + (a / 8) + (a % 16) + (a / 3) * 5 + (a % 7) * 11 + (a / 1) +
           (a % 1) + (a / 1073741824) * 13 + (a % 1073741824);
}

static u64 ref_misc(u64 a, u64 b) {
    u64 larger = a > b ? a : b;
    u64 larger_than_70000 = a > 70000 ? a : 70000;
    return larger + (a & b) + 18446744073709551600ULL + (a & 65535) + larger_than_70000 + 4294967297ULL;
}

static u64 ref_hash(u64 a, u64 b) { return (a + b) * K + (a + 5) * K; }

static u64 ref_loops(u64 n) {
    u64 sum = 0;
    for (u64 i = 0; i < n; i++)
        if (i % 3 == 0) sum += i;
    for (u64 t = 0; t < 5; t++) sum += t * 2;
    sum += 6 * 1000;
    return sum;
}

static void test_arithmetic(void) {
    for (int round = 0; round < 3000; round++) {
        u64 a = interesting(), b = interesting(), c = interesting();
        CHECK(run_ok(0, a, b, c, 0) == ref_arith(a, b, c), "arith %llx %llx %llx", (unsigned long long)a,
              (unsigned long long)b, (unsigned long long)c);
        u64 divisor = interesting() | 1;
        if (round % 3 == 0) divisor = 1 + interesting() % 100;
        CHECK(run_ok(1, a, divisor, 0, 0) == ref_division(a, divisor), "division %llx %llx",
              (unsigned long long)a, (unsigned long long)divisor);
        CHECK(run_ok(2, a, b, 0, 0) == ref_misc(a, b), "misc %llx %llx", (unsigned long long)a,
              (unsigned long long)b);
        CHECK(run_ok(3, a, b, 0, 0) == ref_hash(a, b), "hash %llx %llx", (unsigned long long)a,
              (unsigned long long)b);
    }
    for (u64 n = 0; n < 60; n++) CHECK(run_ok(4, n, 0, 0, 0) == ref_loops(n), "loops %llu", (unsigned long long)n);
    CHECK(run_ok(4, 100000, 0, 0, 0) == ref_loops(100000), "loops 100000");
}

// Words around `base`, which hold what the test puts in them.
#define MIDDLE 3500000

static void test_memory(void) {
    size_t words = 2 * (size_t)MIDDLE + 16;
    u64 *memory = calloc(words, 8);
    u64 *base = memory + MIDDLE;
    CHECK(memory != NULL, "no memory");
    int literal_words[] = {0, 1, 5000, 1000000, 3000000};
    int literal_slots[] = {0, 1, 2000, 40, 1000000, 3000000};
    for (int i = 0; i < 5; i++) base[literal_words[i]] = random_word();
    for (int i = 0; i < 6; i++) base[-1 - literal_slots[i]] = random_word();
    for (u64 b = 0; b < 12; b++) {
        base[b] = random_word();
        base[-1 - (long)b] = random_word();
    }
    for (u64 b = 0; b < 12; b++) {
        u64 expected = base[0] + base[1] * 2 + base[b] + base[-1] + base[-2] * 3 + base[-1 - (long)b] +
                       base[5000] + base[-2001] + base[-41] * 7 + base[1000000] + base[-1000001] +
                       base[3000000] + base[-3000001];
        CHECK(run_ok(5, (u64)base, b, 0, 0) == expected, "memory, index %llu", (unsigned long long)b);
    }
    free(memory);
}

// The numbers at which an address or an operand changes how it is made.
static void test_edges(void) {
    u64 *memory = malloc(20000 * 8);
    for (int i = 0; i < 20000; i++) memory[i] = random_word();
    u64 *w = memory + 10000;
    u8 *b = (u8 *)w;
    for (int round = 0; round < 50; round++) {
        u64 a = interesting();
        u64 expected = (a + 4095) + (a - 4096) + (a + 4097) + (a + 16773120) + (a - 16777216) +
                       w[4095] + w[4096] + w[-32] + w[-33] + get16(b + 8190) + get16(b + 8192) +
                       get16(b + 254) + get16(b + 256) + w[31] + w[32];
        CHECK(run_ok(51, a, (u64)w, 0, 0) == expected, "edges %llx", (unsigned long long)a);
    }
    free(memory);
}

static void test_entries(void) {
    size_t length = 12000;
    u8 *bytes = malloc(length);
    for (size_t i = 0; i < length; i++) bytes[i] = random_word();
    for (int shift = 0; shift < 8; shift++) {
        for (u64 b = 0; b < 40; b += 7) {
            u8 *a = bytes + shift;
            u64 at_b = (u64)a + 2 * b;
            u64 at_1 = (u64)a + 2;
            u64 expected = get16(a + 2 * b) + get16(a + 6) * 2 + (at_b + get64(a + 2 * b)) +
                           (at_1 + get64(a + 2)) + at_b + ((u64)a + 10) + get16(a + 10000);
            CHECK(run_ok(6, (u64)a, b, 0, 0) == expected, "entries, shift %d index %llu", shift,
                  (unsigned long long)b);
        }
    }
    free(bytes);
}

static void test_atomics(void) {
    for (int round = 0; round < 40; round++) {
        u64 cache[400];
        for (int i = 0; i < 400; i++) cache[i] = random_word();
        u64 *a = cache + 200;
        a[2] = 0;
        int succeeds = round % 2;
        a[-4] = succeeds ? 9 : 100 + round;
        u64 b = random_word() | 1, c = 11;
        u64 r = a[1], y = a[11], w = a[-41], z = a[-4];
        u64 x = b + (u64)a;
        u64 expected = x + r * 3 + 0 + b * 5 + y * 7 + z * 11 + w * 13;
        CHECK(run_ok(7, (u64)a, b, c, 0) == expected, "atomics %d", round);
        CHECK(a[2] == b, "the exchange of word 2");
        CHECK(a[-4] == (succeeds ? b : z), "the exchange of slot 3");
    }
}

static void test_constants(void) {
    cache_settings[0] = 0x1000;
    cache_settings[1] = 0x20000;
    CHECK(run_ok(8, 0, 0, 0, 0) == 64, "the limit");
    CHECK(run_ok(9, 0, 0, 0, 0) == 0x1000, "the cache's start");
    CHECK(run_ok(10, 0, 0, 0, 0) == 0x20000, "the cache's size");
    CHECK(run_ok(11, 0, 0, 0, 0) == (u64)built_in_constants, "the constants");
    CHECK(run_ok(12, 0, 0, 0, 0) == (u64)overflow_routine, "the routine that aborts");
}

static void expect_abort(int listing, u64 x, const char *what) {
    int aborted;
    run(listing, x, 0, 0, 0, &aborted);
    CHECK(aborted, "%s should abort", what);
}

static void test_attempts(void) {
    CHECK(run_ok(13, 5, 0, 0, 0) == 105, "guard 5");
    expect_abort(13, 0, "guard 0");
    CHECK(run_ok(14, 5, 0, 0, 0) == 155, "deep 5");
    expect_abort(14, 0, "deep 0");
    CHECK(run_ok(15, 0, 0, 0, 0) == 1, "top1 0");
    CHECK(run_ok(15, 5, 0, 0, 0) == 106, "top1 5");
    CHECK(run_ok(16, 0, 0, 0, 0) == 1, "top2 0");
    CHECK(run_ok(16, 5, 0, 0, 0) == 156, "top2 5");
    CHECK(run_ok(17, 5, 0, 0, 0) == 211, "outer 5");
    // The handler of the first attempt is gone by the time of the call that has none.
    expect_abort(17, 0, "outer 0");
    CHECK(run_ok(18, 0, 0, 0, 0) == 8, "outer2 0");
    CHECK(run_ok(18, 5, 0, 0, 0) == 163, "outer2 5");
    CHECK(run_ok(19, 2, 0, 0, 0) == 11, "room 2");
    expect_abort(19, 1, "room 1");
    CHECK(run_ok(20, 2, 0, 0, 0) == 12, "roomy 2");
    expect_abort(20, 1, "roomy 1, since no room aborts in an attempt too");
}

static void test_calls(void) {
    for (int round = 0; round < 200; round++) {
        u64 a = interesting(), b = interesting(), c = interesting(), d = interesting();
        u64 expected = a + 2 * (b + 1) + 3 * (c + 2) + 4 * (d + 3) + 5 * (a + b) + 6 * (c + d);
        CHECK(run_ok(22, a, b, c, d) == expected, "six arguments");
        u64 v4 = a + 1, v5 = b + 2, v6 = c + 3, v7 = d + 4, v8 = a + b, v9 = c + d, v10 = a + c,
            v11 = b + d, v12 = 3 * 1 + 105;
        u64 frame = a + b * 2 + c * 3 + d * 4 + v4 * 5 + v5 * 6 + v6 * 7 + v7 * 8 + v8 * 9 + v9 * 10 +
                    v10 * 11 + v11 * 12 + v12 * 13;
        CHECK(run_ok(23, a, b, c, d) == frame, "all the variables");
        u64 x = interesting();
        CHECK(run_ok(24, x, 0, 0, 0) == 3 * x + 105, "the chain");
    }
}

static sigjmp_buf fault_env;

static void on_fault(int signal) {
    (void)signal;
    siglongjmp(fault_env, 1);
}

// The chain of 22 procedures is the deepest call, and the stack of that many bytes is all it needs.
static void test_stack(void) {
    // `Reserve.antt`: 16 + 1424 + 112 * 22 bytes.
    const size_t needed = 3904;
    static char alternate[1 << 16];
    stack_t alt = {.ss_sp = alternate, .ss_size = sizeof alternate, .ss_flags = 0};
    sigaltstack(&alt, NULL);
    struct sigaction action;
    memset(&action, 0, sizeof action);
    action.sa_handler = on_fault;
    action.sa_flags = SA_ONSTACK | SA_NODEFER;
    sigaction(SIGSEGV, &action, NULL);
    sigaction(SIGBUS, &action, NULL);

    char *region = mmap(NULL, 8192, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    CHECK(region != MAP_FAILED, "mmap");
    mprotect(region, 4096, PROT_NONE);
    // The usable part is the upper page's first `needed` bytes, with the guard page below it.
    char *top = region + 4096 + needed;
    u64 result = 0;
    int faulted = 0;
    if (sigsetjmp(fault_env, 1)) {
        faulted = 1;
    } else {
        result = call_on_stack(table_addresses[24], top, 7, 0, 0, 0);
    }
    CHECK(!faulted && result == 3 * 7 + 105, "the chain on exactly %zu bytes of stack", needed);

    faulted = 0;
    if (sigsetjmp(fault_env, 1)) {
        faulted = 1;
    } else {
        call_on_stack(table_addresses[24], top - 16, 7, 0, 0, 0);
    }
    CHECK(faulted, "the chain on 16 bytes less should fault");
    munmap(region, 8192);
}

#endif

int main(void) {
#ifdef REAL
    test_read_variant();
    test_write_tag();
    test_write_tag_explicit();
#endif
#ifdef SYNTHETIC
    test_arithmetic();
    test_memory();
    test_entries();
    test_edges();
    test_atomics();
    test_constants();
    test_attempts();
    test_calls();
    test_real_procedures();
    test_stack();
#endif
    printf("%d checks, %d failed\n", checks, failures);
    return failures != 0;
}
