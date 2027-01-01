// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Runs the code that `wrapper_a64_code` prints, on AArch64, with a table and a body of its own.
//
// The wrapper's own work is only in a function's registers, its stack and the list that it leaves below
// `x29`. So each case runs with a table of fake types, all of one size, and a body that records what it
// is given: the registers, `sp`, the words on the stack, and the list. Each check below repeats what the
// x86-64 wrapper does, from `wrapper.rs`, with its own arithmetic.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

// What a type's table has, at the offsets of `recipes::format`: its info, which is also the byte that has
// the alignment's log, and its size.
enum { TYPE_INFO = 3, TYPE_SIZE = 40, ALIGN_LOG = 3, FIRST_SLOT = -16 };

#define WORDS(n) ((n) * 8)

struct input {
    uint64_t x[8];
    uint64_t d[8];
    uint64_t stack[16];
    uint64_t limit;
    uint64_t locals;
};

struct record {
    uint64_t x[8];
    uint64_t sp;
    uint64_t x27;
    uint64_t x28;
    uint64_t d[8];
    uint64_t stack[8];
    uint64_t list[32];
    uint64_t ran;
    uint64_t frame[2];
};

_Static_assert(offsetof(struct input, d) == 64, "input.d");
_Static_assert(offsetof(struct input, stack) == 128, "input.stack");
_Static_assert(offsetof(struct input, limit) == 256, "input.limit");
_Static_assert(offsetof(struct input, locals) == 264, "input.locals");
_Static_assert(offsetof(struct record, sp) == 64, "record.sp");
_Static_assert(offsetof(struct record, d) == 88, "record.d");
_Static_assert(offsetof(struct record, stack) == 152, "record.stack");
_Static_assert(offsetof(struct record, list) == 216, "record.list");
_Static_assert(offsetof(struct record, ran) == 472, "record.ran");
_Static_assert(offsetof(struct record, frame) == 480, "record.frame");

// What a run leaves of the registers that the wrapper keeps.
struct after {
    uint64_t kept[6];  // x19, x20, x21, x27, x28, x29
    uint64_t sp;
};

uint64_t saved_sp, entry_sp, entry_x29, start_calls, start_args[2], filled_pointer;
struct record record;
extern char recipe_marker[8];
char recipe_marker[8];

extern uint64_t run_wrapper(void *code, struct input *input, struct after *after);
extern char overflow_stub[], start_stub[], body_begin[], body_end[], body_literal[], after_call[];

__asm__(
    ".text\n"
    ".balign 16\n"
    ".global run_wrapper\n"
    "run_wrapper:\n"
    "    stp x29, x30, [sp, #-112]!\n"
    "    mov x29, sp\n"
    "    stp x19, x20, [sp, #16]\n"
    "    stp x21, x22, [sp, #32]\n"
    "    stp x23, x24, [sp, #48]\n"
    "    stp x25, x26, [sp, #64]\n"
    "    stp x27, x28, [sp, #80]\n"
    "    str x2, [sp, #96]\n"
    "    adrp x3, saved_sp\n"
    "    mov x4, sp\n"
    "    str x4, [x3, :lo12:saved_sp]\n"
    "    mov x16, x0\n"
    "    mov x17, x1\n"
    // The registers that the wrapper keeps hold marks.
    "    movz x19, #0x1919\n"
    "    movz x20, #0x2020\n"
    "    movz x21, #0x2121\n"
    "    ldr x27, [x17, #256]\n"
    "    ldr x28, [x17, #264]\n"
    "    sub sp, sp, #128\n"
    "    ldp x9, x10, [x17, #128]\n"
    "    stp x9, x10, [sp, #0]\n"
    "    ldp x9, x10, [x17, #144]\n"
    "    stp x9, x10, [sp, #16]\n"
    "    ldp x9, x10, [x17, #160]\n"
    "    stp x9, x10, [sp, #32]\n"
    "    ldp x9, x10, [x17, #176]\n"
    "    stp x9, x10, [sp, #48]\n"
    "    ldp x9, x10, [x17, #192]\n"
    "    stp x9, x10, [sp, #64]\n"
    "    ldp x9, x10, [x17, #208]\n"
    "    stp x9, x10, [sp, #80]\n"
    "    ldp x9, x10, [x17, #224]\n"
    "    stp x9, x10, [sp, #96]\n"
    "    ldp x9, x10, [x17, #240]\n"
    "    stp x9, x10, [sp, #112]\n"
    "    adrp x3, entry_sp\n"
    "    mov x4, sp\n"
    "    str x4, [x3, :lo12:entry_sp]\n"
    "    adrp x3, entry_x29\n"
    "    str x29, [x3, :lo12:entry_x29]\n"
    "    ldr d0, [x17, #64]\n"
    "    ldr d1, [x17, #72]\n"
    "    ldr d2, [x17, #80]\n"
    "    ldr d3, [x17, #88]\n"
    "    ldr d4, [x17, #96]\n"
    "    ldr d5, [x17, #104]\n"
    "    ldr d6, [x17, #112]\n"
    "    ldr d7, [x17, #120]\n"
    "    ldp x0, x1, [x17, #0]\n"
    "    ldp x2, x3, [x17, #16]\n"
    "    ldp x4, x5, [x17, #32]\n"
    "    ldp x6, x7, [x17, #48]\n"
    "    blr x16\n"
    ".global after_call\n"
    "after_call:\n"
    "    ldr x16, [sp, #224]\n"
    "    stp x19, x20, [x16, #0]\n"
    "    stp x21, x27, [x16, #16]\n"
    "    stp x28, x29, [x16, #32]\n"
    "    mov x3, sp\n"
    "    str x3, [x16, #48]\n"
    "    mov x0, #0\n"
    "    add sp, sp, #128\n"
    "    b 1f\n"
    // A function that overflows goes here, with `sp` anywhere.
    ".global overflow_stub\n"
    "overflow_stub:\n"
    "    adrp x16, saved_sp\n"
    "    ldr x16, [x16, :lo12:saved_sp]\n"
    "    mov sp, x16\n"
    "    mov x0, #1\n"
    "1:\n"
    "    ldp x19, x20, [sp, #16]\n"
    "    ldp x21, x22, [sp, #32]\n"
    "    ldp x23, x24, [sp, #48]\n"
    "    ldp x25, x26, [sp, #64]\n"
    "    ldp x27, x28, [sp, #80]\n"
    "    ldp x29, x30, [sp], #112\n"
    "    ret\n"

    // What starts a table. It counts its calls, and changes every register that a function needn't keep.
    ".balign 16\n"
    ".global start_stub\n"
    "start_stub:\n"
    "    adrp x16, start_calls\n"
    "    ldr x17, [x16, :lo12:start_calls]\n"
    "    add x17, x17, #1\n"
    "    str x17, [x16, :lo12:start_calls]\n"
    "    adrp x16, start_args\n"
    "    add x16, x16, :lo12:start_args\n"
    "    stp x0, x1, [x16]\n"
    "    adrp x16, filled_pointer\n"
    "    ldr x9, [x16, :lo12:filled_pointer]\n"
    "    movz x0, #0xdead\n"
    "    mov x1, x0\n"
    "    mov x2, x0\n"
    "    mov x3, x0\n"
    "    mov x4, x0\n"
    "    mov x5, x0\n"
    "    mov x6, x0\n"
    "    mov x7, x0\n"
    "    fmov d0, x0\n"
    "    fmov d1, x0\n"
    "    fmov d2, x0\n"
    "    fmov d3, x0\n"
    "    fmov d4, x0\n"
    "    fmov d5, x0\n"
    "    fmov d6, x0\n"
    "    fmov d7, x0\n"
    "    ret\n"

    // The body. It follows the wrapper's code, which calls it, and records where it is called from.
    ".balign 16\n"
    ".global body_begin\n"
    "body_begin:\n"
    "    adr x16, body_literal\n"
    "    ldr x16, [x16]\n"
    "    stp x0, x1, [x16, #0]\n"
    "    stp x2, x3, [x16, #16]\n"
    "    stp x4, x5, [x16, #32]\n"
    "    stp x6, x7, [x16, #48]\n"
    "    mov x17, sp\n"
    "    str x17, [x16, #64]\n"
    "    str x27, [x16, #72]\n"
    "    str x28, [x16, #80]\n"
    "    str d0, [x16, #88]\n"
    "    str d1, [x16, #96]\n"
    "    str d2, [x16, #104]\n"
    "    str d3, [x16, #112]\n"
    "    str d4, [x16, #120]\n"
    "    str d5, [x16, #128]\n"
    "    str d6, [x16, #136]\n"
    "    str d7, [x16, #144]\n"
    "    ldp x9, x10, [sp, #0]\n"
    "    stp x9, x10, [x16, #152]\n"
    "    ldp x9, x10, [sp, #16]\n"
    "    stp x9, x10, [x16, #168]\n"
    "    ldp x9, x10, [sp, #32]\n"
    "    stp x9, x10, [x16, #184]\n"
    "    ldp x9, x10, [sp, #48]\n"
    "    stp x9, x10, [x16, #200]\n"
    "    sub x17, x6, #256\n"
    "    ldp x9, x10, [x17, #0]\n"
    "    stp x9, x10, [x16, #216]\n"
    "    ldp x9, x10, [x17, #16]\n"
    "    stp x9, x10, [x16, #232]\n"
    "    ldp x9, x10, [x17, #32]\n"
    "    stp x9, x10, [x16, #248]\n"
    "    ldp x9, x10, [x17, #48]\n"
    "    stp x9, x10, [x16, #264]\n"
    "    ldp x9, x10, [x17, #64]\n"
    "    stp x9, x10, [x16, #280]\n"
    "    ldp x9, x10, [x17, #80]\n"
    "    stp x9, x10, [x16, #296]\n"
    "    ldp x9, x10, [x17, #96]\n"
    "    stp x9, x10, [x16, #312]\n"
    "    ldp x9, x10, [x17, #112]\n"
    "    stp x9, x10, [x16, #328]\n"
    "    ldp x9, x10, [x17, #128]\n"
    "    stp x9, x10, [x16, #344]\n"
    "    ldp x9, x10, [x17, #144]\n"
    "    stp x9, x10, [x16, #360]\n"
    "    ldp x9, x10, [x17, #160]\n"
    "    stp x9, x10, [x16, #376]\n"
    "    ldp x9, x10, [x17, #176]\n"
    "    stp x9, x10, [x16, #392]\n"
    "    ldp x9, x10, [x17, #192]\n"
    "    stp x9, x10, [x16, #408]\n"
    "    ldp x9, x10, [x17, #208]\n"
    "    stp x9, x10, [x16, #424]\n"
    "    ldp x9, x10, [x17, #224]\n"
    "    stp x9, x10, [x16, #440]\n"
    "    ldp x9, x10, [x17, #240]\n"
    "    stp x9, x10, [x16, #456]\n"
    "    mov x9, #1\n"
    "    str x9, [x16, #472]\n"
    "    ldp x9, x10, [x6]\n"
    "    stp x9, x10, [x16, #480]\n"
    "    ret\n"
    ".balign 8\n"
    ".global body_literal\n"
    "body_literal:\n"
    "    .quad 0\n"
    ".global body_end\n"
    "body_end:\n");

// One case, as `wrapper_a64_code` prints it.
struct wrapper {
    char name[64];
    int buffers, saved, words, steps, integers, floats;
    int chains[8];
    int chain_count;
    uint8_t code[8192];
    size_t size;
    struct relocation {
        size_t offset;
        char field[16], target[16];
    } relocations[64];
    int relocation_count;
};

static int failures;

#define CHECK(condition, ...)                                   \
    do {                                                        \
        if (!(condition)) {                                     \
            failures++;                                         \
            printf("FAIL %s: ", current);                       \
            printf(__VA_ARGS__);                                \
            printf("\n");                                       \
        }                                                       \
    } while (0)

static const char *current = "";

// Fake tables: every word of a table points to one type, whose size is fixed.
static uint64_t type_area[8];
static uint64_t table_area[1024], filled_area[1024];

static uint64_t *type_table(void) { return &type_area[2]; }

// The ready word, at 16 below the table, is read with `ldar`, or with `ldur` and then `dmb ish`, so that
// the reads of the other words come after it.
static int orders_ready(const struct wrapper *it) {
    for (size_t at = 0; at + 8 <= it->size; at += 4) {
        uint32_t word, next;
        memcpy(&word, it->code + at, 4);
        memcpy(&next, it->code + at + 4, 4);
        if ((word & 0xFFFFFC00u) == 0xC8DFFC00u) return 1;
        if ((word & 0xFFFFFC00u) == 0xF85F0000u && next == 0xD5033BBFu) return 1;
    }
    return 0;
}

static void fill_tables(void) {
    type_area[0] = TYPE_INFO;  // [type - 16]: its info, and so the log of its alignment
    type_area[1] = TYPE_SIZE;  // [type - 8]
    for (int i = 0; i < 1024; i++) {
        table_area[i] = filled_area[i] = (uint64_t)type_table();
    }
}

static uint64_t *table(void) { return &table_area[512]; }
static uint64_t *filled(void) { return &filled_area[512]; }

// Where the wrapper's code and its body go. Calls reach 128 MiB, and this is in the program.
static uint8_t region[16384] __attribute__((aligned(4096)));

static uint32_t word_at(const uint8_t *code, size_t offset) {
    uint32_t word;
    memcpy(&word, code + offset, 4);
    return word;
}

static void put_word(uint8_t *code, size_t offset, uint32_t word) { memcpy(code + offset, &word, 4); }

static void relocate(uint8_t *code, struct wrapper *it) {
    uint64_t base = (uint64_t)code;
    for (int i = 0; i < it->relocation_count; i++) {
        struct relocation *r = &it->relocations[i];
        uint64_t target = !strcmp(r->target, "overflow") ? (uint64_t)overflow_stub
                        : !strcmp(r->target, "start")    ? (uint64_t)start_stub
                                                         : (uint64_t)recipe_marker;
        uint64_t place = base + r->offset;
        uint32_t word = word_at(code, r->offset);
        if (!strcmp(r->field, "branch")) {
            word |= (uint32_t)(((int64_t)(target - place) / 4) & 0x3FFFFFF);
        } else if (!strcmp(r->field, "page")) {
            int64_t pages = (int64_t)(target >> 12) - (int64_t)(place >> 12);
            word |= (uint32_t)((pages & 3) << 29) | (uint32_t)(((pages >> 2) & 0x7FFFF) << 5);
        } else if (!strcmp(r->field, "low")) {
            word |= (uint32_t)((target & 0xFFF) << 10);
        } else {
            printf("FAIL %s: a relocation of kind %s\n", current, r->field);
            failures++;
        }
        put_word(code, r->offset, word);
    }
}

// The list's size, which the wrapper's second instruction takes from `x29`: `sub x9, x29, #size`.
static int64_t decoded_list_size(const uint8_t *code) {
    uint32_t word = word_at(code, 8);
    if ((word & 0xFF8003FF) == 0xD10003A9) {
        return (int64_t)((word >> 10) & 0xFFF) << ((word >> 22) & 1 ? 12 : 0);
    }
    return -1;
}

static uint64_t align_down(uint64_t value, uint64_t alignment) { return value & ~(alignment - 1); }

// What the wrapper does to `sp`, by the x86-64 wrapper's arithmetic with every write of `sp` rounded to 16. `candidates` are the numbers that it
// compares with the limit, in order.
struct expected {
    uint64_t list_size, buffer[16], storage_end, final_sp, candidates[64];
    int candidate_count;
};

static void expect_sp(struct wrapper *it, uint64_t anchor, struct expected *e) {
    e->list_size = ((24 + 8 * it->buffers) + 8 + 8 * it->saved + 15) / 16 * 16;
    e->candidate_count = 0;
    uint64_t sp = anchor - e->list_size;
    e->candidates[e->candidate_count++] = sp;
    for (int i = 0; i < it->buffers; i++) {
        sp = align_down(sp - TYPE_SIZE, 16);
        e->candidates[e->candidate_count++] = sp;
        e->buffer[i] = sp;
    }
    e->storage_end = sp;
    if (it->chain_count > 0) {
        e->candidates[e->candidate_count++] = sp;
        uint64_t lowest = sp;
        for (int c = 0; c < it->chain_count; c++) {
            uint64_t end = e->storage_end;
            for (int t = 0; t < it->chains[c]; t++) {
                end = align_down(end - TYPE_SIZE, 1ull << ALIGN_LOG);
                e->candidates[e->candidate_count++] = end;
            }
            if (end < lowest) lowest = end;
            lowest = align_down(lowest, 16);
            e->candidates[e->candidate_count++] = lowest;
        }
        sp = lowest;
    }
    sp = align_down(sp - WORDS(it->words), 16);
    e->candidates[e->candidate_count++] = sp;
    e->final_sp = sp;
}

enum Mode { READY, UNREADY };

// Runs the wrapper once. Returns 0 if it called the body, and 1 if it went to the overflow.
static int run(struct wrapper *it, enum Mode mode, uint64_t limit, struct expected *e, bool check) {
    static const uint64_t arguments[8] = {0x1111111111110001, 0x2222222222220002, 0x3333333333330003,
                                          0x4444444444440004, 0x5555555555550005, 0x6666666666660006,
                                          0, 0x7777777777770007};
    struct input input;
    memset(&input, 0, sizeof input);
    memcpy(input.x, arguments, sizeof arguments);
    input.x[6] = (uint64_t)table();
    for (int i = 0; i < 8; i++) input.d[i] = 0xD0D0000000000000ull + i;
    for (int i = 0; i < 16; i++) input.stack[i] = 0x5757000000000000ull + i;
    input.limit = limit;
    input.locals = 0x28282828;

    memset(&record, 0, sizeof record);
    start_calls = 0;
    filled_pointer = (uint64_t)filled();
    table()[FIRST_SLOT / 8] = mode == UNREADY ? 0 : (uint64_t)type_table();

    uint8_t *code = region;
    size_t body = (it->size + 15) / 16 * 16;
    if (body != it->size) {
        // The body's alignment is the wrapper's own, which pads its code to a multiple of 16.
        printf("FAIL %s: the code is %zu bytes, and not a multiple of 16\n", current, it->size);
        failures++;
    }
    memcpy(code, it->code, it->size);
    size_t body_size = (size_t)(body_end - body_begin);
    memcpy(code + it->size, body_begin, body_size);
    uint64_t literal_at = (uint64_t)(body_literal - body_begin);
    uint64_t address = (uint64_t)&record;
    memcpy(code + it->size + literal_at, &address, 8);
    relocate(code, it);
    __builtin___clear_cache((char *)code, (char *)code + it->size + body_size);

    struct after after;
    memset(&after, 0, sizeof after);
    int overflowed = (int)run_wrapper(code, &input, &after);

    if (!check) return overflowed;
    uint64_t anchor = entry_sp - 16;
    expect_sp(it, anchor, e);
    if (overflowed) {
        CHECK(!record.ran, "the body ran as well");
        return overflowed;
    }

    CHECK(record.ran == 1, "the body ran %llu times", (unsigned long long)record.ran);
    // What the function takes in registers reaches the body as it was. The other registers needn't.
    for (int i = 0; i < it->integers; i++) CHECK(record.x[i] == arguments[i], "x%d changed to %llx", i, (unsigned long long)record.x[i]);
    for (int i = 0; i < it->floats; i++) CHECK(record.d[i] == input.d[i], "d%d changed to %llx", i, (unsigned long long)record.d[i]);
    CHECK(record.x[6] == anchor, "the body got x6 = %llx, not x29 = %llx", (unsigned long long)record.x[6], (unsigned long long)anchor);
    CHECK(record.x27 == limit && record.x28 == input.locals, "x27 or x28 changed");
    for (int i = 0; i < it->words; i++) CHECK(record.stack[i] == input.stack[i], "stack word %d changed", i);

    CHECK(decoded_list_size((uint8_t *)code) == (int64_t)e->list_size, "the list takes %lld bytes, not %llu",
          (long long)decoded_list_size(code), (unsigned long long)e->list_size);
    CHECK(record.sp == e->final_sp, "sp is %llx, not %llx", (unsigned long long)record.sp, (unsigned long long)e->final_sp);
    CHECK(record.sp % 16 == 0, "sp is not a multiple of 16");

    // The frame record, which the wrapper made first.
    CHECK(record.frame[0] == entry_x29, "the frame record has the wrong x29");
    CHECK(record.frame[1] == (uint64_t)after_call, "the frame record has the wrong x30");

    // The list: word `i` below `x29` is `list[31 - i]`, and `list[31]` is the word at `x29 - 8`.
    uint64_t own = mode == UNREADY && it->steps ? (uint64_t)filled() : (uint64_t)table();
    CHECK(record.list[31] == own, "the table in the list is %llx, not %llx", (unsigned long long)record.list[31], (unsigned long long)own);
    for (int i = 0; i < it->buffers; i++)
        CHECK(record.list[29 - i] == e->buffer[i], "buffer %d is %llx, not %llx", i, (unsigned long long)record.list[29 - i], (unsigned long long)e->buffer[i]);
    if (it->chain_count > 0) {
        CHECK(record.list[30] == e->storage_end, "storage ends at %llx, not %llx", (unsigned long long)record.list[30], (unsigned long long)e->storage_end);
        int depth = 24 + 8 * it->buffers;
        CHECK(record.list[(256 - depth) / 8] == input.x[6], "the table's register was not kept: %llx", (unsigned long long)record.list[(256 - depth) / 8]);
        CHECK(record.list[(256 - depth - 8) / 8] == input.x[7], "the result's register was not kept");
    }

    // What the start did.
    uint64_t starts = it->steps && mode == UNREADY ? 1 : 0;
    CHECK(start_calls == starts, "start was called %llu times, not %llu", (unsigned long long)start_calls, (unsigned long long)starts);
    if (starts) {
        CHECK(start_args[0] == (uint64_t)recipe_marker, "start got the recipe %llx", (unsigned long long)start_args[0]);
        CHECK(start_args[1] == (uint64_t)table(), "start got the descriptor %llx", (unsigned long long)start_args[1]);
    }

    // The registers that the wrapper keeps.
    CHECK(after.kept[0] == 0x1919 && after.kept[1] == 0x2020 && after.kept[2] == 0x2121, "x19 to x21 changed");
    CHECK(after.kept[3] == limit && after.kept[4] == input.locals, "x27 or x28 changed by the end");
    CHECK(after.kept[5] == entry_x29, "x29 was not restored");
    CHECK(after.sp == entry_sp, "sp was not restored");
    return 0;
}

static void test_case(struct wrapper *it) {
    current = it->name;
    if (it->size == 0) {
        printf("FAIL %s: it has no code\n", it->name);
        failures++;
        return;
    }
    printf("case %s: %zu bytes, %d buffers, %d chains, %d words\n", it->name, it->size, it->buffers, it->chain_count, it->words);
    struct expected e;
    memset(&e, 0, sizeof e);

    CHECK(!it->steps || orders_ready(it), "no barrier after the read of the ready word");
    for (int mode = READY; mode <= UNREADY; mode++) {
        if (mode == UNREADY && !it->steps) continue;
        run(it, (enum Mode)mode, 0x10000, &e, true);

        // Each number that the wrapper compares with the limit passes when it is the limit, and fails
        // when the limit is one more. So the lowest decides.
        uint64_t lowest = e.candidates[0];
        for (int i = 1; i < e.candidate_count; i++) {
            if (e.candidates[i] < lowest) lowest = e.candidates[i];
        }
        struct expected unused;
        int at_most = run(it, (enum Mode)mode, lowest, &unused, true);
        CHECK(at_most == 0, "it overflowed with the limit at %llx, where the lowest number is", (unsigned long long)lowest);
        int too_high = run(it, (enum Mode)mode, lowest + 1, &unused, true);
        CHECK(too_high == 1, "it didn't overflow with the limit above %llx", (unsigned long long)lowest);
        for (int i = 0; i < e.candidate_count; i++) {
            int overflowed = run(it, (enum Mode)mode, e.candidates[i] + 1, &unused, true);
            CHECK(overflowed == 1, "it didn't overflow with the limit above number %d", i);
        }
    }
}

static int read_cases(struct wrapper *cases, int most) {
    char line[32768];
    int count = -1;
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "refused", 7)) {
            printf("FAIL: %s", line);
            failures++;
        } else if (!strncmp(line, "case ", 5)) {
            count++;
            if (count >= most) return count;
            memset(&cases[count], 0, sizeof cases[count]);
            line[strcspn(line, "\n")] = 0;
            strncpy(cases[count].name, line + 5, sizeof cases[count].name - 1);
        } else if (!strncmp(line, "expect ", 7)) {
            struct wrapper *it = &cases[count];
            char chains[64] = "";
            sscanf(line, "expect buffers %d saved %d words %d steps %d integers %d floats %d chains %63s", &it->buffers, &it->saved, &it->words, &it->steps, &it->integers, &it->floats, chains);
            for (char *p = chains; *p && strcmp(chains, "-");) {
                it->chains[it->chain_count++] = atoi(p);
                char *comma = strchr(p, ',');
                if (!comma) break;
                p = comma + 1;
            }
        } else if (!strncmp(line, "code ", 5)) {
            struct wrapper *it = &cases[count];
            for (char *p = line + 5; p[0] >= '0' && p[1] >= '0'; p += 2) {
                char byte[3] = {p[0], p[1], 0};
                it->code[it->size++] = (uint8_t)strtoul(byte, NULL, 16);
            }
        } else if (!strncmp(line, "reloc ", 6)) {
            struct wrapper *it = &cases[count];
            struct relocation *r = &it->relocations[it->relocation_count++];
            sscanf(line, "reloc %zu %15s %15s", &r->offset, r->field, r->target);
        }
    }
    return count + 1;
}

int main(void) {
    static struct wrapper cases[16];
    int count = read_cases(cases, 16);
    if (count == 0) {
        printf("FAIL: no cases\n");
        return 1;
    }
    if (mprotect(region, sizeof region, PROT_READ | PROT_WRITE | PROT_EXEC)) {
        perror("mprotect");
        return 1;
    }
    fill_tables();
    for (int i = 0; i < count; i++) test_case(&cases[i]);
    printf(failures ? "%d checks failed\n" : "all checks passed\n", failures);
    return failures != 0;
}
